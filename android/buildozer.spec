[app]
title = PVC Production
package.name = pvcproduction
package.domain = com.factory
source.dir = .
source.include_exts = py,kv,png,jpg,ttf
version = 1.0.0
requirements = python3,kivy,requests,jdatetime
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,ACCESS_NETWORK_STATE
android.api = 33
android.sdk_path = /home/runner/.buildozer/android/platform/android-sdk
android.skip_update = True
android.skip_update = False
android.accept_sdk_license = True
android.minapi = 23
android.archs = arm64-v8a, armeabi-v7a

[buildozer]
log_level = 2
warn_on_root = 1
