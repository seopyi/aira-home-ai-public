from PyInstaller.utils.hooks import copy_metadata


datas = []
hiddenimports = ["webrtcvad"]

for package_name in ("webrtcvad-wheels", "webrtcvad"):
    try:
        datas += copy_metadata(package_name)
        break
    except Exception:
        pass
