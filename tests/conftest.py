import os

# Settings are loaded at import time; give tests harmless dummy values so
# importing the API never needs a real database configuration.
os.environ.setdefault("DATABASE_HOST", "localhost")
os.environ.setdefault("DATABASE_NAME", "masterdata_test")
os.environ.setdefault("DATABASE_USER", "test")
os.environ.setdefault("DATABASE_PASSWORD", "test")
