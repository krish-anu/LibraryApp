import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:libraryapp/core/constants/server_constant.dart';
import 'package:libraryapp/core/services/authenticated_http_client.dart';

/// Result of a call to the backend session API.
@immutable
class SessionApiResponse {
  final int statusCode;
  final Map<String, dynamic> body;

  const SessionApiResponse(this.statusCode, [this.body = const {}]);

  bool get ok => statusCode >= 200 && statusCode < 300;
}

/// Backend endpoints used for presence tracking. Injectable for tests.
abstract class SessionTrackingApi {
  Future<SessionApiResponse> register(Map<String, dynamic> payload);
  Future<SessionApiResponse> heartbeat(String sessionId);
  Future<SessionApiResponse> end(String sessionId);
}

/// Persistence for the two session identifiers. Injectable for tests.
abstract class SessionIdStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

class SecureSessionIdStore implements SessionIdStore {
  const SecureSessionIdStore();

  static const FlutterSecureStorage _storage = FlutterSecureStorage();

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> write(String key, String value) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);
}

class HttpSessionTrackingApi implements SessionTrackingApi {
  const HttpSessionTrackingApi();

  static const Map<String, String> _json = {'Content-Type': 'application/json'};

  Uri _uri(String path) => Uri.parse('${ServerConstant.serverURL}$path');

  Future<SessionApiResponse> _wrap(Future<dynamic> request) async {
    final response = await request;
    Map<String, dynamic> body = const {};
    try {
      final decoded = jsonDecode(response.body as String);
      if (decoded is Map<String, dynamic>) body = decoded;
    } catch (_) {
      // Non-JSON bodies (proxies, HTML error pages) are ignored.
    }
    return SessionApiResponse(response.statusCode as int, body);
  }

  @override
  Future<SessionApiResponse> register(Map<String, dynamic> payload) => _wrap(
    AuthenticatedHttpClient.post(
      _uri('/sessions'),
      headers: _json,
      body: jsonEncode(payload),
    ),
  );

  @override
  Future<SessionApiResponse> heartbeat(String sessionId) => _wrap(
    AuthenticatedHttpClient.post(
      _uri('/sessions/${Uri.encodeComponent(sessionId)}/heartbeat'),
      headers: _json,
    ),
  );

  @override
  Future<SessionApiResponse> end(String sessionId) => _wrap(
    AuthenticatedHttpClient.post(
      _uri('/sessions/${Uri.encodeComponent(sessionId)}/logout'),
      headers: _json,
    ),
  );
}

/// Reports *presence* (not authentication) for the signed-in user.
///
/// * A random client session ID is created at sign-in and kept in secure
///   storage until sign-out, so restoring the app or refreshing the access
///   token resumes the same backend session instead of creating a new one.
/// * Heartbeats are sent only while the app is in the foreground. When the
///   app is paused, hidden or killed no heartbeat is sent and the backend
///   derives "away"/"offline" from the last heartbeat time.
/// * Failures (offline, server errors) never affect the user: the next
///   heartbeat simply tries again.
/// * The user identity is never sent by the app; the backend takes it from
///   the verified access token.
class SessionTrackingService with WidgetsBindingObserver {
  SessionTrackingService({
    SessionTrackingApi api = const HttpSessionTrackingApi(),
    SessionIdStore store = const SecureSessionIdStore(),
    Duration defaultInterval = const Duration(seconds: 60),
    String? platformOverride,
    bool observeLifecycle = true,
  }) : _api = api,
       _store = store,
       _interval = defaultInterval,
       _platformOverride = platformOverride,
       _observeLifecycle = observeLifecycle;

  static SessionTrackingService instance = SessionTrackingService();

  static const String clientSessionKey = 'app_client_session_id';
  static const String serverSessionKey = 'app_server_session_id';
  static const Duration _callTimeout = Duration(seconds: 10);
  static const String _appVersion = String.fromEnvironment(
    'APP_VERSION',
    defaultValue: '',
  );

  final SessionTrackingApi _api;
  final SessionIdStore _store;
  final String? _platformOverride;
  final bool _observeLifecycle;

  Duration _interval;
  Timer? _timer;
  bool _active = false;
  bool _foreground = true;
  bool _observing = false;
  String? _clientSessionId;
  String? _serverSessionId;
  DateTime? _lastSuccess;
  Future<void>? _startInFlight;
  Future<void>? _registerInFlight;
  Future<void>? _heartbeatInFlight;

  bool get isActive => _active;
  bool get isHeartbeating => _timer != null;
  String? get serverSessionId => _serverSessionId;
  String? get clientSessionId => _clientSessionId;
  Duration get heartbeatInterval => _interval;

  String get platform {
    if (_platformOverride != null) return _platformOverride;
    if (kIsWeb) return 'web';
    switch (defaultTargetPlatform) {
      case TargetPlatform.android:
        return 'android';
      case TargetPlatform.iOS:
        return 'ios';
      case TargetPlatform.macOS:
        return 'macos';
      case TargetPlatform.windows:
        return 'windows';
      case TargetPlatform.linux:
        return 'linux';
      case TargetPlatform.fuchsia:
        return 'unknown';
    }
  }

  /// Monitoring headers for every authenticated API call. Lets the backend
  /// attribute audit events to this device session.
  Map<String, String> get requestHeaders => {
    'X-Client-App': 'mobile',
    'X-Client-Platform': platform,
    'X-Session-ID': ?_serverSessionId,
  };

  /// Starts tracking after a successful sign-in (`login`) or after an
  /// existing sign-in was restored at app start (`restore`).
  Future<void> start({required String reason}) {
    final inFlight = _startInFlight;
    if (inFlight != null) return inFlight;
    final call = _start(reason).whenComplete(() => _startInFlight = null);
    _startInFlight = call;
    return call;
  }

  Future<void> _start(String reason) async {
    _active = true;
    _attachObserver();
    final storedClient = await _safeRead(clientSessionKey);
    final storedServer = await _safeRead(serverSessionKey);
    if (!_active) return;
    _clientSessionId ??= storedClient;
    _serverSessionId ??= storedServer;
    if (_clientSessionId == null) {
      _clientSessionId = _generateId();
      await _safeWrite(clientSessionKey, _clientSessionId!);
    }
    await _register(reason);
    if (_active && _foreground) _startTimer();
  }

  /// Ends this device's session on the backend (explicit sign-out). Other
  /// devices of the same user are not affected. Must run while the access
  /// token is still valid.
  Future<void> end() async {
    final sessionId = _serverSessionId ?? await _safeRead(serverSessionKey);
    _stopTracking();
    if (sessionId != null) {
      try {
        await _api.end(sessionId).timeout(_callTimeout);
      } catch (error) {
        // The backend expires idle sessions on its own.
        debugPrint('Session end not reported: ${error.runtimeType}');
      }
    }
    await _clearStoredIds();
  }

  /// Forgets the local session without calling the backend, used when the
  /// tokens were rejected and the API can no longer be called.
  Future<void> clearLocal() async {
    _stopTracking();
    await _clearStoredIds();
  }

  /// Sends a heartbeat now. Normally invoked by the timer.
  Future<void> heartbeat() {
    final inFlight = _heartbeatInFlight;
    if (inFlight != null) return inFlight;
    final beat = _heartbeat().whenComplete(() => _heartbeatInFlight = null);
    _heartbeatInFlight = beat;
    return beat;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final foreground = state == AppLifecycleState.resumed;
    if (foreground == _foreground) return;
    _foreground = foreground;
    if (!_active) return;
    if (foreground) {
      // Coming back: report immediately (presence may already show "away")
      // and resume the periodic heartbeat.
      unawaited(heartbeat());
      _startTimer();
    } else {
      // Paused, hidden, inactive or detached: no background heartbeats.
      _cancelTimer();
    }
  }

  Future<void> _heartbeat() async {
    if (!_active) return;
    final sessionId = _serverSessionId;
    if (sessionId == null) {
      await _register('restore');
      return;
    }
    try {
      final response = await _api.heartbeat(sessionId).timeout(_callTimeout);
      if (!_active) return;
      if (response.ok) {
        _lastSuccess = DateTime.now();
        _applyInterval(response.body['next_heartbeat_seconds']);
      } else if (response.statusCode == 404 || response.statusCode == 410) {
        // The backend ended or expired this session (idle timeout, admin
        // action, data retention). The user is still signed in, so resume
        // with a fresh session.
        _serverSessionId = null;
        await _safeDelete(serverSessionKey);
        await _register('restore');
      }
    } catch (error) {
      // Offline or server unavailable: try again on the next tick.
      debugPrint('Session heartbeat failed: ${error.runtimeType}');
    }
  }

  Future<void> _register(String reason) {
    final inFlight = _registerInFlight;
    if (inFlight != null) return inFlight;
    final call = _doRegister(
      reason,
    ).whenComplete(() => _registerInFlight = null);
    _registerInFlight = call;
    return call;
  }

  Future<void> _doRegister(String reason) async {
    final clientId = _clientSessionId;
    if (!_active || clientId == null) return;
    final payload = <String, dynamic>{
      'client_session_id': clientId,
      'platform': platform,
      'app_source': 'mobile',
      'reason': reason,
      if (_appVersion.isNotEmpty) 'app_version': _appVersion,
    }..removeWhere((_, value) => value == null);
    try {
      final response = await _api.register(payload).timeout(_callTimeout);
      if (!response.ok) return;
      final session = response.body['session'];
      final id = session is Map ? session['id'] : null;
      if (!_active || _clientSessionId != clientId) {
        // Signed out while registering: close the session just created.
        if (id is String && id.isNotEmpty) {
          await _api.end(id).timeout(_callTimeout);
        }
        return;
      }
      if (id is String && id.isNotEmpty) {
        _serverSessionId = id;
        _lastSuccess = DateTime.now();
        await _safeWrite(serverSessionKey, id);
      }
      _applyInterval(response.body['heartbeat_interval_seconds']);
    } catch (error) {
      debugPrint('Session registration failed: ${error.runtimeType}');
    }
  }

  void _applyInterval(Object? seconds) {
    if (seconds is! int || seconds < 15 || seconds > 3600) return;
    final next = Duration(seconds: seconds);
    if (next == _interval) return;
    _interval = next;
    if (_timer != null) _startTimer();
  }

  void _startTimer() {
    _cancelTimer();
    _timer = Timer.periodic(_interval, (_) => unawaited(heartbeat()));
  }

  void _cancelTimer() {
    _timer?.cancel();
    _timer = null;
  }

  void _stopTracking() {
    _active = false;
    _cancelTimer();
    _detachObserver();
    _serverSessionId = null;
    _clientSessionId = null;
    _lastSuccess = null;
  }

  /// Time of the last successful backend call (diagnostics/tests).
  DateTime? get lastSuccess => _lastSuccess;

  void _attachObserver() {
    if (!_observeLifecycle || _observing) return;
    WidgetsBinding.instance.addObserver(this);
    _observing = true;
    final current = WidgetsBinding.instance.lifecycleState;
    if (current != null) _foreground = current == AppLifecycleState.resumed;
  }

  void _detachObserver() {
    if (!_observing) return;
    WidgetsBinding.instance.removeObserver(this);
    _observing = false;
  }

  Future<void> _clearStoredIds() async {
    await _safeDelete(serverSessionKey);
    await _safeDelete(clientSessionKey);
  }

  Future<String?> _safeRead(String key) async {
    try {
      final value = await _store.read(key);
      return (value == null || value.isEmpty) ? null : value;
    } catch (_) {
      return null;
    }
  }

  Future<void> _safeWrite(String key, String value) async {
    try {
      await _store.write(key, value);
    } catch (_) {}
  }

  Future<void> _safeDelete(String key) async {
    try {
      await _store.delete(key);
    } catch (_) {}
  }

  static String _generateId() {
    final random = Random.secure();
    final bytes = List<int>.generate(16, (_) => random.nextInt(256));
    return bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  }
}
