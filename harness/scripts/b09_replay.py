"""B09 output adapter for the unchanged B08 wrapper and original B07 replay reader."""
import sys
from pathlib import Path
import b08_replay_run as original

if __name__=='__main__':
 dest=Path(sys.argv[1]).resolve();dest.mkdir(parents=True,exist_ok=True)
 original.ROUND=dest
 sys.argv=[sys.argv[0]]+sys.argv[2:]
 original.main()
