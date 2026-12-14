"""Isolated batch entry point for the Sept30 supplemental frozen queue."""
import jin10_batch as batch
from prepare_jin10_sept30 import WORK, VERSION

def configure():
    batch.WORK = WORK
    batch.VERSION = VERSION
    return batch

if __name__ == '__main__':
    configure().main()
