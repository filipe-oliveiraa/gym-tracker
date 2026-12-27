"""SQLite storage. One file in the add-on's /data folder, included in HA backups."""
import os
import sqlite3
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS exercises (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    muscle TEXT NOT NULL DEFAULT 'Other',
    equipment TEXT NOT NULL DEFAULT 'Other',
    created_by TEXT,
    UNIQUE(name COLLATE NOCASE)
);
CREATE TABLE IF NOT EXISTS routines (
    id INTEGER PRIMARY KEY,
    user TEXT NOT NULL,
    name TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS routine_items (
    id INTEGER PRIMARY KEY,
    routine_id INTEGER NOT NULL REFERENCES routines(id) ON DELETE CASCADE,
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    position INTEGER NOT NULL,
    sets INTEGER NOT NULL DEFAULT 3,
    reps INTEGER NOT NULL DEFAULT 10,
    rest_s INTEGER NOT NULL DEFAULT 120
);
CREATE TABLE IF NOT EXISTS workouts (
    id INTEGER PRIMARY KEY,
    user TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT 'Workout',
    routine_id INTEGER REFERENCES routines(id) ON DELETE SET NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS workouts_user ON workouts(user, started_at);
CREATE TABLE IF NOT EXISTS workout_exercises (
    id INTEGER PRIMARY KEY,
    workout_id INTEGER NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    position INTEGER NOT NULL,
    rest_s INTEGER NOT NULL DEFAULT 120,
    UNIQUE(workout_id, exercise_id)
);
CREATE TABLE IF NOT EXISTS sets (
    id INTEGER PRIMARY KEY,
    workout_id INTEGER NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
    exercise_id INTEGER NOT NULL REFERENCES exercises(id),
    position INTEGER NOT NULL,
    weight REAL NOT NULL DEFAULT 0,
    reps INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    done_at TEXT
);
CREATE INDEX IF NOT EXISTS sets_ex ON sets(exercise_id, done);
"""

# (name, muscle, equipment)
SEED = [
    ("Bench Press", "Chest", "Barbell"), ("Incline Bench Press", "Chest", "Barbell"),
    ("Dumbbell Bench Press", "Chest", "Dumbbell"), ("Incline Dumbbell Press", "Chest", "Dumbbell"),
    ("Chest Press (Machine)", "Chest", "Machine"), ("Pec Deck", "Chest", "Machine"),
    ("Cable Fly", "Chest", "Cable"), ("Dips", "Chest", "Bodyweight"), ("Push-up", "Chest", "Bodyweight"),
    ("Deadlift", "Back", "Barbell"), ("Romanian Deadlift", "Hamstrings", "Barbell"),
    ("Barbell Row", "Back", "Barbell"), ("Dumbbell Row", "Back", "Dumbbell"),
    ("Pull-up", "Back", "Bodyweight"), ("Chin-up", "Back", "Bodyweight"),
    ("Lat Pulldown", "Back", "Cable"), ("Seated Cable Row", "Back", "Cable"),
    ("T-Bar Row", "Back", "Machine"), ("Face Pull", "Shoulders", "Cable"),
    ("Overhead Press", "Shoulders", "Barbell"), ("Dumbbell Shoulder Press", "Shoulders", "Dumbbell"),
    ("Shoulder Press (Machine)", "Shoulders", "Machine"), ("Lateral Raise", "Shoulders", "Dumbbell"),
    ("Cable Lateral Raise", "Shoulders", "Cable"), ("Rear Delt Fly", "Shoulders", "Dumbbell"),
    ("Squat", "Quads", "Barbell"), ("Front Squat", "Quads", "Barbell"), ("Leg Press", "Quads", "Machine"),
    ("Hack Squat", "Quads", "Machine"), ("Bulgarian Split Squat", "Quads", "Dumbbell"),
    ("Lunge", "Quads", "Dumbbell"), ("Leg Extension", "Quads", "Machine"),
    ("Leg Curl", "Hamstrings", "Machine"), ("Hip Thrust", "Glutes", "Barbell"),
    ("Calf Raise", "Calves", "Machine"), ("Barbell Curl", "Biceps", "Barbell"),
    ("Dumbbell Curl", "Biceps", "Dumbbell"), ("Hammer Curl", "Biceps", "Dumbbell"),
    ("Cable Curl", "Biceps", "Cable"), ("Preacher Curl", "Biceps", "Machine"),
    ("Triceps Pushdown", "Triceps", "Cable"), ("Overhead Triceps Extension", "Triceps", "Cable"),
    ("Skull Crusher", "Triceps", "Barbell"), ("Close-Grip Bench Press", "Triceps", "Barbell"),
    ("Plank", "Core", "Bodyweight"), ("Cable Crunch", "Core", "Cable"),
    ("Hanging Leg Raise", "Core", "Bodyweight"), ("Ab Wheel", "Core", "Other"),
]


# Versioned, additive migrations. The DB on the Pi holds real history: never drop or rewrite data here.
# Append (version, sql) pairs; each runs once, in order, in one transaction, and bumps PRAGMA user_version.
# sql may hold several statements separated by ";".
MIGRATIONS: list[tuple[int, str]] = [
    (1, "-- baseline: SCHEMA above"),
    (2, "CREATE INDEX IF NOT EXISTS sets_workout ON sets(workout_id, exercise_id, position)"),
    (3, """
        ALTER TABLE workouts ADD COLUMN source TEXT NOT NULL DEFAULT 'app';
        ALTER TABLE workouts ADD COLUMN import_batch TEXT;
        ALTER TABLE workouts ADD COLUMN import_key TEXT;
        CREATE UNIQUE INDEX IF NOT EXISTS workouts_import_key ON workouts(user, import_key) WHERE import_key IS NOT NULL;
        CREATE INDEX IF NOT EXISTS workouts_import_batch ON workouts(import_batch)
    """),
    # Load semantics: weight_mode 'total' (bar + plates, machine stack) or 'each' (per dumbbell, per hand, per side).
    # unilateral = one side at a time; sets then hold reps (left) and reps_r (right).
    (4, """
        ALTER TABLE exercises ADD COLUMN weight_mode TEXT NOT NULL DEFAULT 'total';
        ALTER TABLE exercises ADD COLUMN unilateral INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE sets ADD COLUMN reps_r INTEGER;
        UPDATE exercises SET weight_mode = 'each' WHERE equipment = 'Dumbbell' AND created_by IS NULL;
        UPDATE exercises SET unilateral = 1 WHERE created_by IS NULL AND name IN
            ('Bulgarian Split Squat', 'Lunge', 'Dumbbell Row');
        INSERT OR IGNORE INTO exercises(name, muscle, equipment, weight_mode, unilateral) VALUES
            ('Single-Leg Press', 'Quads', 'Machine', 'total', 1),
            ('Single-Leg Extension', 'Quads', 'Machine', 'total', 1),
            ('Single-Leg Curl', 'Hamstrings', 'Machine', 'total', 1),
            ('Single-Leg Romanian Deadlift', 'Hamstrings', 'Dumbbell', 'each', 1),
            ('Step-up', 'Quads', 'Dumbbell', 'each', 1),
            ('Single-Arm Cable Row', 'Back', 'Cable', 'total', 1),
            ('Single-Arm Lat Pulldown', 'Back', 'Cable', 'total', 1),
            ('Concentration Curl', 'Biceps', 'Dumbbell', 'each', 1),
            ('Single-Arm Overhead Press', 'Shoulders', 'Dumbbell', 'each', 1)
    """),
    # Nutrition: foods (cached from Open Food Facts or created by hand), what each person ate, daily goals.
    # Nutrients are per 100 g (or 100 ml when unit = 'ml').
    (5, """
        CREATE TABLE IF NOT EXISTS foods (
            id INTEGER PRIMARY KEY,
            source TEXT NOT NULL DEFAULT 'custom',
            barcode TEXT UNIQUE,
            name TEXT NOT NULL,
            brand TEXT NOT NULL DEFAULT '',
            unit TEXT NOT NULL DEFAULT 'g',
            kcal REAL NOT NULL DEFAULT 0,
            protein REAL NOT NULL DEFAULT 0,
            carbs REAL NOT NULL DEFAULT 0,
            fat REAL NOT NULL DEFAULT 0,
            fiber REAL,
            sugar REAL,
            salt REAL,
            serving_g REAL,
            serving_label TEXT,
            created_by TEXT,
            updated_at TEXT
        );
        CREATE INDEX IF NOT EXISTS foods_name ON foods(name COLLATE NOCASE);
        CREATE TABLE IF NOT EXISTS food_logs (
            id INTEGER PRIMARY KEY,
            user TEXT NOT NULL,
            day TEXT NOT NULL,
            meal TEXT NOT NULL DEFAULT 'snack',
            food_id INTEGER NOT NULL REFERENCES foods(id),
            grams REAL NOT NULL,
            logged_at TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'app',
            import_batch TEXT
        );
        CREATE INDEX IF NOT EXISTS food_logs_user_day ON food_logs(user, day);
        CREATE INDEX IF NOT EXISTS food_logs_food ON food_logs(user, food_id);
        CREATE TABLE IF NOT EXISTS nutrition_goals (
            user TEXT PRIMARY KEY,
            kcal REAL, protein REAL, carbs REAL, fat REAL
        )
    """),
    # Warm-up sets (kept out of records and volume), a note per exercise in a workout, supersets
    # (exercises with the same superset value are done in rounds).
    (6, """
        ALTER TABLE sets ADD COLUMN kind TEXT NOT NULL DEFAULT 'normal';
        ALTER TABLE workout_exercises ADD COLUMN note TEXT NOT NULL DEFAULT '';
        ALTER TABLE workout_exercises ADD COLUMN superset INTEGER
    """),
    # RIR (reps in reserve): a target per set (from the routine plan or last time) and what was actually left.
    # Drop sets are sets of kind 'drop' placed right after the set they continue.
    (7, """
        ALTER TABLE sets ADD COLUMN target_rir INTEGER;
        ALTER TABLE sets ADD COLUMN rir INTEGER;
        ALTER TABLE routine_items ADD COLUMN rir_plan TEXT NOT NULL DEFAULT ''
    """),
    # Search aliases for foods (generic foods carry English and accent-free names)
    (8, "ALTER TABLE foods ADD COLUMN aliases TEXT NOT NULL DEFAULT ''"),
    # Machines: one exercise done on different stations (e.g. big vs small cable tower) keeps separate
    # "last time" values per station. exercises.variants is a '|' separated list; '' = no stations.
    (9, """
        ALTER TABLE exercises ADD COLUMN variants TEXT NOT NULL DEFAULT '';
        ALTER TABLE workout_exercises ADD COLUMN variant TEXT NOT NULL DEFAULT ''
    """),
    # Food favourites (per person, with an optional category) and recipes (a food made of other foods)
    (10, """
        CREATE TABLE IF NOT EXISTS food_favorites (
            user TEXT NOT NULL,
            food_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
            category TEXT NOT NULL DEFAULT '',
            created_at TEXT,
            PRIMARY KEY (user, food_id)
        );
        CREATE TABLE IF NOT EXISTS recipe_items (
            recipe_id INTEGER NOT NULL REFERENCES foods(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            food_id INTEGER NOT NULL REFERENCES foods(id),
            grams REAL NOT NULL,
            PRIMARY KEY (recipe_id, position)
        );
        ALTER TABLE foods ADD COLUMN cooked_g REAL
    """),
    # Double progression: a rep range per routine exercise (reps = top of the range), copied into the workout.
    # Cardio sessions and small per-person settings (cardio goal per week).
    (11, """
        ALTER TABLE routine_items ADD COLUMN rep_min INTEGER;
        ALTER TABLE workout_exercises ADD COLUMN rep_min INTEGER;
        ALTER TABLE workout_exercises ADD COLUMN rep_max INTEGER;
        CREATE TABLE IF NOT EXISTS cardio (
            id INTEGER PRIMARY KEY,
            user TEXT NOT NULL,
            day TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'Treadmill',
            minutes INTEGER NOT NULL,
            avg_bpm INTEGER,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT
        );
        CREATE INDEX IF NOT EXISTS cardio_user_day ON cardio(user, day);
        CREATE TABLE IF NOT EXISTS user_settings (
            user TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (user, key)
        )
    """),
    # Body weight per day (trend and maintenance estimate) and saved meals, shared between people or not.
    (12, """
        CREATE TABLE IF NOT EXISTS body_weights (
            user TEXT NOT NULL,
            day TEXT NOT NULL,
            kg REAL NOT NULL,
            created_at TEXT,
            PRIMARY KEY (user, day)
        );
        CREATE TABLE IF NOT EXISTS meals (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            created_by TEXT NOT NULL,
            shared INTEGER NOT NULL DEFAULT 1,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS meal_items (
            meal_id INTEGER NOT NULL REFERENCES meals(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            food_id INTEGER NOT NULL REFERENCES foods(id),
            grams REAL NOT NULL,
            PRIMARY KEY (meal_id, position)
        )
    """),
    # 13: routines grouped in plans (a person can follow one plan at a time: "Lisboa" at the gym, "Alentejo" at home)
    (13, "ALTER TABLE routines ADD COLUMN plan TEXT NOT NULL DEFAULT ''"),
    # 14: exercises held for time (plank): sets store seconds in `reps`
    (14, "ALTER TABLE exercises ADD COLUMN unit TEXT NOT NULL DEFAULT 'reps'"),
    # 15: foods copied from the reference table (INSA) remember their code there
    (15, """ALTER TABLE foods ADD COLUMN ref TEXT;
            CREATE UNIQUE INDEX IF NOT EXISTS foods_ref ON foods(ref) WHERE ref IS NOT NULL"""),
]


def seed_generic_foods(conn: sqlite3.Connection) -> None:
    """Adds any built-in generic food that is missing (by name). Never touches existing rows."""
    from .generic_foods import GENERIC
    for name, aliases, unit, kcal, p, c, f, fiber, sugar, serving, label in GENERIC:
        conn.execute("""INSERT INTO foods(source, name, aliases, unit, kcal, protein, carbs, fat, fiber, sugar, serving_g,
                                          serving_label, created_by)
                        SELECT 'generic', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'built-in'
                        WHERE NOT EXISTS (SELECT 1 FROM foods WHERE source = 'generic' AND name = ?)""",
                     (name, aliases, unit, kcal, p, c, f, fiber, sugar, serving, label, name))


def migrate(conn: sqlite3.Connection) -> int:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version, sql in MIGRATIONS:
        if version > current:
            conn.execute("BEGIN")
            try:
                for stmt in sql.split(";"):
                    if stmt.strip() and not stmt.strip().startswith("--"):
                        conn.execute(stmt)
                conn.execute(f"PRAGMA user_version = {int(version)}")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            current = version
    return current


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or DATA_DIR / "gym.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    # Seed before migrating: migrations may refine the seeded rows (e.g. migration 4 sets weight modes)
    if conn.execute("SELECT COUNT(*) FROM exercises").fetchone()[0] == 0:
        conn.executemany("INSERT INTO exercises(name, muscle, equipment) VALUES (?,?,?)", SEED)
    migrate(conn)
    seed_generic_foods(conn)
    return conn
