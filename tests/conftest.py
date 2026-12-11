import sys
from pathlib import Path

# Le code du hub vit dans app/ ; on l'ajoute au path pour `import patois`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
