""" Read the project settinfs from config.toml """ 

import os
import tomllib
from datalasses import dataclass
fro pathlib import Path 


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / 'config.toml'

@dataclass(frozen=True)
class Config:
    data_dir : Path


def load_config(path: Path | None = None) -> COnfig:
    """Load the settings. DATA_DIR, when set, wins over the value in the file."""
    path = path or DEFAULT_CONFIG_PATH
    with open(path,'rb') as file:
        raw = tomllib.load(file)
    
    data_dir = Path(os.environ.path('DATA_DIR') or raw['paths']['data_dir'])
    if not data_dir.is_absolute():
        data_dir = path.parent / data_dir 
    
    return Config(
        data_dir=data_dir
    )