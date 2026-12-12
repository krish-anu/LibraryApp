import 'dart:async';

import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:libraryapp/core/services/session_tracking_service.dart';

class FakeStore implements SessionIdStore {
  final Map<String, String> values = {};

  @override
  Future<void> delete(String key) async => values.remove(key);

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async => values[key] = value;
}

class FakeApi implements SessionTrackingApi {
  final List<Map<String, dynamic>> registrations = [];
  final List<String> heartbeats = [];
  final List<String> ended = [];
  int heartbeatStatus = 200;
  Object? heartbeatError;
  Object? registerError;
  int nextId = 1;

  @override
  Future<SessionApiResponse> register(Map<String, dynamic> payload) async {
    if (registerError != null) throw registerError!;
    registrations.add(payload);
    return SessionApiResponse(201, {
      'session': {'id': 'server-${nextId++}'},
      'heartbeat_interval_seconds': 60,
      'created': true,
    });
  }

  @override
  Future<SessionApiResponse> heartbeat(String sessionId) async {
    if (heartbeatError != null) throw heartbeatError!;
    heartbeats.add(sessionId);
    return SessionApiResponse(heartbeatStatus, {'next_heartbeat_seconds': 60});
  }

  @override
  Future<SessionApiResponse> end(String sessionId) async {
    ended.add(sessionId);
    return const SessionApiResponse(200, {'ended': true});
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late FakeApi api;
  late FakeStore store;
  late SessionTrackingService service;

  SessionTrackingService build({bool observe = false}) =>
      SessionTrackingService(
        api: api,
        store: store,
        platformOverride: 'android',
        observeLifecycle: observe,
      );

  setUp(() {
    api = FakeApi();
    store = FakeStore();
    service = build();
  });

  tearDown(() => service.clearLocal());

  test('login registers a session with device metadata only', () async {
    await service.start(reason: 'login');

    expect(api.registrations, hasLength(1));
    final payload = api.registrations.single;
    expect(payload['reason'], 'login');
    expect(payload['platform'], 'android');
    expect(payload['app_source'], 'mobile');
    expect(payload['client_session_id'], matches(RegExp(r'^[a-f0-9]{32}$')));
    // Identity is never sent by the client.
    expect(payload.keys, isNot(contains('user_id')));
    expect(service.serverSessionId, 'server-1');
    expect(store.values[SessionTrackingService.serverSessionKey], 'server-1');
    expect(service.isHeartbeating, isTrue);
  });

  test('request headers carry platform, app and session id', () async {
    expect(service.requestHeaders, {
      'X-Client-App': 'mobile',
      'X-Client-Platform': 'android',
    });
    await service.start(reason: 'login');
    expect(service.requestHeaders['X-Session-ID'], 'server-1');
    expect(service.requestHeaders.keys, isNot(contains('Authorization')));
  });

  test('restoring the app reuses the stored client session id', () async {
    await service.start(reason: 'login');
    final clientId = service.clientSessionId;

    // Simulate an app restart: new service instance, same secure storage.
    final restarted = build();
    await restarted.start(reason: 'restore');

    expect(api.registrations, hasLength(2));
    expect(api.registrations.last['client_session_id'], clientId);
    expect(api.registrations.last['reason'], 'restore');
    await restarted.clearLocal();
  });

  test('concurrent starts register only once', () async {
    await Future.wait([
      service.start(reason: 'login'),
      service.start(reason: 'login'),
    ]);
    expect(api.registrations, hasLength(1));
  });

  test('heartbeat uses the server session id', () async {
    await service.start(reason: 'login');
    await service.heartbeat();
    expect(api.heartbeats, ['server-1']);
    expect(service.lastSuccess, isNotNull);
  });

  test('expired or ended sessions are re-registered as restore', () async {
    await service.start(reason: 'login');
    api.heartbeatStatus = 410;
    await service.heartbeat();

    expect(api.registrations, hasLength(2));
    expect(api.registrations.last['reason'], 'restore');
    expect(service.serverSessionId, 'server-2');
  });

  test('network failures are tolerated and tracking continues', () async {
    await service.start(reason: 'login');
    api.heartbeatError = TimeoutException('offline');
    await service.heartbeat();
    expect(service.isActive, isTrue);
    expect(service.serverSessionId, 'server-1');

    api.heartbeatError = null;
    await service.heartbeat();
    expect(api.heartbeats, ['server-1']);
  });

  test(
    'registration failure does not throw and retries on next beat',
    () async {
      api.registerError = TimeoutException('offline');
      await service.start(reason: 'login');
      expect(service.serverSessionId, isNull);

      api.registerError = null;
      await service.heartbeat();
      expect(service.serverSessionId, 'server-1');
      expect(api.registrations.single['reason'], 'restore');
    },
  );

  test('logout ends only this session and clears stored ids', () async {
    await service.start(reason: 'login');
    await service.end();

    expect(api.ended, ['server-1']);
    expect(service.isActive, isFalse);
    expect(service.isHeartbeating, isFalse);
    expect(store.values, isEmpty);

    await service.heartbeat();
    expect(api.heartbeats, isEmpty);
  });

  test('logout during registration closes the new session', () async {
    final starting = service.start(reason: 'login');
    await service.end();
    await starting;
    expect(service.isActive, isFalse);
    expect(service.isHeartbeating, isFalse);
    expect(api.registrations.length, api.ended.length);
  });

  test('a new login after logout starts a new client session', () async {
    await service.start(reason: 'login');
    final first = service.clientSessionId;
    await service.end();
    await service.start(reason: 'login');
    expect(service.clientSessionId, isNot(first));
  });

  test('expired tokens clear local state without calling the API', () async {
    await service.start(reason: 'login');
    await service.clearLocal();
    expect(api.ended, isEmpty);
    expect(store.values, isEmpty);
    expect(service.requestHeaders.containsKey('X-Session-ID'), isFalse);
  });

  testWidgets('heartbeats stop in the background and resume in foreground', (
    tester,
  ) async {
    final observed = build(observe: true);
    await tester.runAsync(() => observed.start(reason: 'login'));
    expect(observed.isHeartbeating, isTrue);

    for (final state in [
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
    ]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    expect(observed.isHeartbeating, isFalse);

    for (final state in [
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    expect(observed.isHeartbeating, isTrue);
    await tester.runAsync(() => Future<void>.delayed(Duration.zero));
    expect(api.heartbeats, isNotEmpty);

    await tester.runAsync(observed.end);
  });

  test('server-provided interval is applied within safe bounds', () async {
    await service.start(reason: 'login');
    expect(service.heartbeatInterval, const Duration(seconds: 60));
  });
}
