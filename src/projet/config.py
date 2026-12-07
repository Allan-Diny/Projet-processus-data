""" Read the project settinfs from config.toml """ 

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path 


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / 'config.toml'

@dataclass(frozen=True)
class Config:
    data_dir : Path
    vg_hp_url : str
    vg_url : str
    rawg_api_key : str
    rawg_url : str


def load_config(path: Path | None = None) -> Config:
    """Load the settings. DATA_DIR, when set, wins over the value in the file."""
    path = path or DEFAULT_CONFIG_PATH
    with open(path,'rb') as file:
        raw = tomllib.load(file)
    
    data_dir = Path(os.environ.get('DATA_DIR') or raw['PATHS']['data_dir'])
    vg_url = raw['URL']['vgchartz_url']
    vg_home_page_url =  raw['URL']['vgchartz_home_page_url']
    api = raw.get('API', {})
    rawg_api_key = os.environ.get('RAWG_API_KEY') or api.get('rawg_api', '')
    rawg_url = api.get('rawg_url') or raw['URL']['rawg_url']

    if not data_dir.is_absolute():
        data_dir = path.parent / data_dir 
    
    return Config(
        data_dir=data_dir,
        vg_url =  vg_url,
        vg_hp_url=vg_home_page_url,
        rawg_api_key=rawg_api_key,
        rawg_url=rawg_url
    )