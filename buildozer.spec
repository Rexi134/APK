[app]
title = REXI TERMINAL
package.name = rexiterminal
package.domain = com.rexi
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,txt
version = 1.0
requirements = python3,kivy==2.2.1,ptyprocess
orientation = portrait
fullscreen = 0

# Background 24/7 foreground service permissions
android.permissions = READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE,INTERNET,FOREGROUND_SERVICE,WAKE_LOCK,POST_NOTIFICATIONS
android.api = 33
android.minapi = 21
android.ndk = 25b
android.ndk_api = 24
android.archs = arm64-v8a,armeabi-v7a
android.allow_backup = True
android.private_storage = False

# python-for-android develop branch (fixed build)
p4a.branch = develop
p4a.fork = kivy
