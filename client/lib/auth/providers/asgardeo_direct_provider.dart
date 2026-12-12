import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:riverpod_annotation/riverpod_annotation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:libraryapp/auth/services/asgardeo_direct_auth_service.dart';
import 'package:libraryapp/core/providers/current_user_notifier.dart';
import 'package:libraryapp/core/services/authenticated_http_client.dart';
import 'package:libraryapp/core/services/notification_service.dart';
import 'package:libraryapp/core/services/session_tracking_service.dart';

part 'asgardeo_direct_provider.g.dart';

/// State for direct Asgardeo authentication
class AsgardeoDirectState {
  final bool isLoggedIn;
  final bool isLoading;
  final String? accessToken;
  final String? refreshToken;
  final String? idToken;
  final String? error;
  final AsgardeoUser? user;

  const AsgardeoDirectState({
    this.isLoggedIn = false,
    this.isLoading = false,
    this.accessToken,
    this.refreshToken,
    this.idToken,
    this.error,
    this.user,
  });

  AsgardeoDirectState copyWith({
    bool? isLoggedIn,
    bool? isLoading,
    String? accessToken,
    String? refreshToken,
    String? idToken,
    String? error,
    AsgardeoUser? user,
    bool clearError = false,
    bool clearTokens = false,
    bool clearUser = false,
  }) {
    return AsgardeoDirectState(
      isLoggedIn: isLoggedIn ?? this.isLoggedIn,
      isLoading: isLoading ?? this.isLoading,
      accessToken: clearTokens ? null : (accessToken ?? this.accessToken),
      refreshToken: clearTokens ? null : (refreshToken ?? this.refreshToken),
      idToken: clearTokens ? null : (idToken ?? this.idToken),
      error: clearError ? null : (error ?? this.error),
      user: clearUser ? null : (user ?? this.user),
    );
  }
}

/// Provider for direct Asgardeo authentication
@Riverpod(keepAlive: true)
class AsgardeoDirectAuth extends _$AsgardeoDirectAuth {
  final AsgardeoDirectAuthService _authService = AsgardeoDirectAuthService();
  final FlutterSecureStorage _secureStorage = const FlutterSecureStorage();

  static const String _accessTokenKey = 'asgardeo_access_token';
  static const String _refreshTokenKey = 'asgardeo_refresh_token';
  static const String _idTokenKey = 'asgardeo_id_token';

  @override
  AsgardeoDirectState build() {
    AuthenticatedHttpClient.configureTokenRefresher(refreshAccessToken);
    AuthenticatedHttpClient.configureSessionExpiredHandler(expireSession);
    AuthenticatedHttpClient.configureContextHeaders(
      () => SessionTrackingService.instance.requestHeaders,
    );
    // Try to restore session on startup
    _restoreSession();
    return const AsgardeoDirectState();
  }

  /// Restore session from secure storage
  Future<void> _restoreSession() async {
    try {
      final accessToken = await _secureStorage.read(key: _accessTokenKey);
      final refreshToken = await _secureStorage.read(key: _refreshTokenKey);
      final idToken = await _secureStorage.read(key: _idTokenKey);

      if (accessToken != null) {
        state = state.copyWith(
          isLoggedIn: false,
          isLoading: true,
          accessToken: accessToken,
          refreshToken: refreshToken,
          idToken: idToken,
        );

        // Fetch user info. If the stored access token expired while the app
        // was closed, renew it once and retry without forcing a new login.
        var restored = await getUserInfo();
        if (!restored &&
            state.refreshToken != null &&
            await refreshAccessToken()) {
          restored = await getUserInfo();
        }
        if (restored) {
          state = state.copyWith(isLoggedIn: true, isLoading: false);
          // Resume this device's presence session (same client session ID,
          // so restoring never creates a duplicate session).
          unawaited(SessionTrackingService.instance.start(reason: 'restore'));
        } else if (state.isLoading) {
          await expireSession();
        }
      }
    } catch (e) {
      debugPrint('Error restoring session: $e');
      await expireSession();
    }
  }

  /// Save tokens to secure storage
  Future<void> _saveTokens(AsgardeoTokenResponse tokens) async {
    try {
      await _secureStorage.write(
        key: _accessTokenKey,
        value: tokens.accessToken,
      );
      if (tokens.refreshToken != null) {
        await _secureStorage.write(
          key: _refreshTokenKey,
          value: tokens.refreshToken!,
        );
      }
      if (tokens.idToken != null) {
        await _secureStorage.write(key: _idTokenKey, value: tokens.idToken!);
      }
    } catch (e) {
      debugPrint('Error saving tokens: $e');
    }
  }

  /// Clear tokens from secure storage
  Future<void> _clearTokens() async {
    try {
      await _secureStorage.delete(key: _accessTokenKey);
      await _secureStorage.delete(key: _refreshTokenKey);
      await _secureStorage.delete(key: _idTokenKey);
    } catch (e) {
      debugPrint('Error clearing tokens: $e');
    }
  }

  /// Login inside the app using WSO2 App-Native Authentication and PKCE.
  Future<bool> login({
    required String username,
    required String password,
  }) async {
    state = state.copyWith(isLoading: true, clearError: true);

    final result = await _authService.login(
      username: username,
      password: password,
    );

    if (result.success && result.data != null) {
      final tokens = result.data!;
      await _saveTokens(tokens);

      state = state.copyWith(
        isLoggedIn: false,
        isLoading: true,
        accessToken: tokens.accessToken,
        refreshToken: tokens.refreshToken,
        idToken: tokens.idToken,
      );

      final syncResult = await _authService.syncUserWithBackend(
        accessToken: tokens.accessToken,
      );
      if (!syncResult.success) {
        await _authService.revokeToken(tokens.accessToken);
        await _clearTokens();
        state = state.copyWith(
          isLoggedIn: false,
          isLoading: false,
          error:
              syncResult.error ?? 'This account cannot access the mobile app.',
          clearTokens: true,
          clearUser: true,
        );
        return false;
      }

      // Fetch user info after login
      final loadedUserInfo = await getUserInfo(syncWithBackend: false);
      if (!loadedUserInfo) {
        await _authService.revokeToken(tokens.accessToken);
        await _clearTokens();
        state = state.copyWith(
          isLoggedIn: false,
          isLoading: false,
          error: 'Unable to load your account. Please sign in again.',
          clearTokens: true,
          clearUser: true,
        );
        return false;
      }

      state = state.copyWith(isLoggedIn: true, isLoading: false);
      unawaited(SessionTrackingService.instance.start(reason: 'login'));
      return true;
    } else {
      state = state.copyWith(
        isLoading: false,
        error: result.error ?? 'Login failed',
      );
      return false;
    }
  }

  /// Register a new user
  Future<bool> register({
    required String email,
    required String password,
    required String firstName,
    required String lastName,
    String? username,
    String? phoneNumber,
    String? streetAddress,
    String? locality,
    String? region,
    String? postalCode,
    String? country,
  }) async {
    state = state.copyWith(isLoading: true, clearError: true);

    final result = await _authService.register(
      email: email,
      password: password,
      firstName: firstName,
      lastName: lastName,
      username: username,
      phoneNumber: phoneNumber,
      streetAddress: streetAddress,
      locality: locality,
      region: region,
      postalCode: postalCode,
      country: country,
    );

    if (result.success) {
      state = state.copyWith(isLoading: false);
      return true;
    } else {
      state = state.copyWith(
        isLoading: false,
        error: result.error ?? 'Registration failed',
      );
      return false;
    }
  }

  /// Update user information
  Future<bool> updateUserInfo({
    String? firstName,
    String? lastName,
    String? phoneNumber,
    String? streetAddress,
    String? locality,
    String? region,
    String? postalCode,
    String? country,
    String? picture,
  }) async {
    if (state.accessToken == null) {
      state = state.copyWith(error: 'No access token available');
      return false;
    }

    state = state.copyWith(isLoading: true, clearError: true);

    final result = await _authService.updateUserInfo(
      accessToken: state.accessToken!,
      firstName: firstName,
      lastName: lastName,
      phoneNumber: phoneNumber,
      streetAddress: streetAddress,
      locality: locality,
      region: region,
      postalCode: postalCode,
      country: country,
      picture: picture,
    );

    if (result.success) {
      // Refresh user info after update
      await getUserInfo();
      state = state.copyWith(isLoading: false);
      return true;
    } else {
      state = state.copyWith(
        isLoading: false,
        error: result.error ?? 'Update failed',
      );
      return false;
    }
  }

  /// Get user info from Asgardeo
  Future<bool> getUserInfo({bool syncWithBackend = true}) async {
    if (state.accessToken == null) {
      state = state.copyWith(error: 'No access token available');
      return false;
    }

    final result = await _authService.getUserInfo(state.accessToken!);

    if (result.success && result.data != null) {
      state = state.copyWith(user: result.data, clearError: true);
      if (syncWithBackend) {
        final syncResult = await _authService.syncUserWithBackend(
          accessToken: state.accessToken!,
        );
        if (!syncResult.success) {
          debugPrint(
            'Backend user sync failed: ${syncResult.error ?? 'unknown error'}',
          );
          await expireSession(
            message:
                syncResult.error ??
                'This account cannot access the mobile app.',
          );
          return false;
        }
      }
      return true;
    } else {
      state = state.copyWith(error: result.error);
      return false;
    }
  }

  /// Refresh the access token
  Future<bool> refreshAccessToken() async {
    if (state.refreshToken == null) {
      await expireSession();
      return false;
    }

    final result = await _authService.refreshToken(state.refreshToken!);

    if (result.success && result.data != null) {
      final tokens = result.data!;
      await _saveTokens(tokens);

      state = state.copyWith(
        accessToken: tokens.accessToken,
        refreshToken: tokens.refreshToken ?? state.refreshToken,
        idToken: tokens.idToken ?? state.idToken,
        clearError: true,
      );
      return true;
    }

    await expireSession();
    return false;
  }

  /// Clear the local session when the backend or IdP rejects stored tokens.
  Future<void> expireSession({
    String message = 'Your session expired. Please sign in again.',
  }) async {
    await SessionTrackingService.instance.clearLocal();
    await _clearTokens();
    ref.read(currentUserProvider.notifier).clearUser();
    state = AsgardeoDirectState(error: message);
  }

  /// Logout and clear session
  Future<void> logout() async {
    state = state.copyWith(isLoading: true);

    // End this device's app session while the token is still valid. Other
    // devices of the same user stay signed in.
    await SessionTrackingService.instance.end();

    // Revoke token on server
    if (state.accessToken != null) {
      await NotificationService.instance.unregisterDeviceTokenFromBackend(
        accessToken: state.accessToken!,
      );
      final result = await _authService.logoutWithBackend(
        accessToken: state.accessToken!,
      );
      if (!result.success) {
        await _authService.revokeToken(state.accessToken!);
      }
    }

    // Clear local storage
    await _clearTokens();

    // Reset state
    state = const AsgardeoDirectState();
  }

  /// Clear error message
  void clearError() {
    state = state.copyWith(clearError: true);
  }
}
