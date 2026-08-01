"""Importer ici chaque module de step pour qu'il s'enregistre dans STEP_REGISTRY."""

from . import id_hash  # noqa: F401
from . import random_death_date  # noqa: F401
from . import random_day  # noqa: F401
from . import random_birth_year  # noqa: F401
from . import fix_death_leap_year  # noqa: F401
from . import fix_unknown_month  # noqa: F401
from . import fix_invalid_day31  # noqa: F401
from . import fix_out_of_range_date  # noqa: F401
from . import random_death_date_mortality  # noqa: F401
from . import fix_birth_year_prefix  # noqa: F401
from . import fix_death_before_birth  # noqa: F401
from . import random_birth_year_mortality  # noqa: F401
from . import fix_missing_name_particle  # noqa: F401
from . import add_computed_columns  # noqa: F401
from . import add_week_columns  # noqa: F401
from . import add_geo_columns  # noqa: F401
from . import drop_unused_columns  # noqa: F401
from . import fix_commune_naissance  # noqa: F401
from . import add_commune_deces_column  # noqa: F401
from . import fill_commune_deces  # noqa: F401
from . import add_iso_distance_columns  # noqa: F401
from . import fill_iso_columns  # noqa: F401
from . import fill_distance  # noqa: F401
from . import create_prenoms_table  # noqa: F401
from . import fill_prenoms  # noqa: F401
