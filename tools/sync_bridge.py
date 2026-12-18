"""Single source for the shared SDK and menu helper shipped with standalone mods."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def sync():
    for name in ('jimbobs-multiplayer','jimbobs-custom-characters'):
        dest = ROOT/'mods'/name/'web'
        if not dest.is_dir(): continue
        shutil.copyfile(ROOT/'core/hw-mod-sdk.js',dest/'game-compat.js')
        shutil.copyfile(ROOT/'src/native-ui.js',dest/'native-ui.js')


if __name__=='__main__':
    sync()
