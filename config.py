import os
from dotenv import load_dotenv

load_dotenv()

MASTER_DB = {
    "host":     os.getenv("DB_HOST",        "localhost"),
    "port":     int(os.getenv("DB_MASTER_PORT", "3306")),
    "user":     os.getenv("DB_USER",        "root"),
    "password": os.getenv("DB_PASSWORD",    ""),
    "database": os.getenv("DB_NAME",        "library_db"),
}

SLAVE_DB = {
    "host":     os.getenv("DB_HOST",        "localhost"),
    "port":     int(os.getenv("DB_SLAVE_PORT",  "3307")),
    "user":     os.getenv("DB_USER",        "root"),
    "password": os.getenv("DB_PASSWORD",    ""),
    "database": os.getenv("DB_NAME",        "library_db"),
}