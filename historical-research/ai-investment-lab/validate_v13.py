from pathlib import Path
import ast
for p in [Path('run_v13.py'),Path('src/features.py'),Path('src/research_v103.py'),Path('src/health_aware.py')]:
    ast.parse(p.read_text(encoding='utf-8'))
print('OK: V1.3 Health-Aware Walk-Forward Experiment Python validation passed.')
