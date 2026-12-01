"""Optional Django-native per-process connection pool, not a shared proxy."""
import os

def configure_pool(database):
    if os.environ.get("DB_POOL_ENABLED", "false").lower() != "true":
        return
    size = int(os.environ.get("DB_POOL_SIZE", "4"))
    if not 1 <= size <= 16:
        raise ValueError("DB_POOL_SIZE must be between 1 and 16")
    database["CONN_MAX_AGE"] = 0
    database["CONN_HEALTH_CHECKS"] = True
    database.setdefault("OPTIONS", {})["pool"] = {
        "min_size": 1, "max_size": size, "timeout": 3,
        "max_idle": 60, "max_lifetime": 600, "num_workers": 1,
    }
