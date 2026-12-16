Public Happy Wheels mod library.

The launcher reads catalog.json from:
https://raw.githubusercontent.com/MathewRegier/happy-wheels-ghost-relay/main/mod-store/catalog.json

Launcher self-updates come from jhwml, not this catalog:
https://raw.githubusercontent.com/MathewRegier/jhwml/main/mod-store/launcher.json

To publish a mod update, bump the version in the mod's mod.json, run `python tools/publish_mod_store.py`, then commit and push relay/mod-store.
To publish a launcher EXE, bump tools/launcher_version.py, build, then run `python tools/publish_launcher.py`.
