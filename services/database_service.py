from .database_connection import db_connection

async def initialize_database():
    """Initialize database tables if they don't exist."""
    create_events_table_query = """
    CREATE TABLE IF NOT EXISTS events (
        id SERIAL PRIMARY KEY,
        guild_id BIGINT NOT NULL,
        date DATE NOT NULL,
        type VARCHAR(50) NOT NULL,
        name VARCHAR(255) DEFAULT '',
        creator_id BIGINT DEFAULT 0,
        creator_name VARCHAR(100) DEFAULT '',
        UNIQUE(guild_id, date, type)
    );
    """
    
    create_index_query = """
    CREATE INDEX IF NOT EXISTS idx_events_guild_date 
    ON events (guild_id, date);
    """

    create_schedule_config_table_query = """
    CREATE TABLE IF NOT EXISTS schedule_config (
        guild_id BIGINT PRIMARY KEY,
        channel_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL,
        briefing_channel_id BIGINT
    );
    """

    ensure_schedule_config_columns_query = """
    ALTER TABLE schedule_config
        ADD COLUMN IF NOT EXISTS briefing_channel_id BIGINT;
    """

    ensure_log_channel_id_query = """
    ALTER TABLE schedule_config
        ADD COLUMN IF NOT EXISTS log_channel_id BIGINT;
    """

    create_mission_polls_table_query = """
    CREATE TABLE IF NOT EXISTS mission_polls (
        id SERIAL PRIMARY KEY,
        guild_id BIGINT NOT NULL,
        poll_message_id BIGINT NOT NULL,
        channel_id BIGINT NOT NULL,
        target_event_id INTEGER NOT NULL REFERENCES events(id),
        framework_filter VARCHAR(50) NOT NULL,
        composition_filter VARCHAR(50) DEFAULT 'All',
        mission_thread_ids JSONB NOT NULL DEFAULT '[]',
        poll_end_time TIMESTAMPTZ NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'active',
        winning_thread_id BIGINT,
        created_by BIGINT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """

    ensure_links_message_id_query = """
    ALTER TABLE mission_polls
        ADD COLUMN IF NOT EXISTS links_message_id BIGINT;
    """

    create_mission_polls_index_query = """
    CREATE INDEX IF NOT EXISTS idx_mission_polls_guild_status
        ON mission_polls (guild_id, status);
    """

    create_mission_polls_end_time_index_query = """
    CREATE INDEX IF NOT EXISTS idx_mission_polls_end_time
        ON mission_polls (poll_end_time) WHERE status = 'active';
    """

    # ── Leave of Absence tables ────────────────────────────────────────

    create_loa_table_query = """
    CREATE TABLE IF NOT EXISTS leave_of_absence (
        id SERIAL PRIMARY KEY,
        guild_id BIGINT NOT NULL,
        user_id BIGINT NOT NULL,
        start_date DATE NOT NULL,
        end_date DATE NOT NULL,
        reason TEXT,
        expired BOOLEAN NOT NULL DEFAULT FALSE,
        notified BOOLEAN NOT NULL DEFAULT FALSE,
        message_id BIGINT,
        channel_id BIGINT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """

    create_loa_guild_active_index_query = """
    CREATE INDEX IF NOT EXISTS idx_loa_guild_active
        ON leave_of_absence (guild_id) WHERE expired = FALSE;
    """

    create_loa_user_active_index_query = """
    CREATE INDEX IF NOT EXISTS idx_loa_user_active
        ON leave_of_absence (guild_id, user_id) WHERE expired = FALSE;
    """

    create_loa_config_table_query = """
    CREATE TABLE IF NOT EXISTS loa_config (
        guild_id BIGINT PRIMARY KEY,
        channel_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL
    );
    """

    # ── Platoon Roster tables ──────────────────────────────────────────

    create_roster_config_table_query = """
    CREATE TABLE IF NOT EXISTS roster_config (
        guild_id   BIGINT PRIMARY KEY,
        channel_id BIGINT NOT NULL,
        message_id BIGINT NOT NULL
    );
    """

    create_roster_members_table_query = """
    CREATE TABLE IF NOT EXISTS roster_members (
        id          SERIAL PRIMARY KEY,
        guild_id    BIGINT  NOT NULL,
        user_id     BIGINT  NOT NULL,
        nickname    VARCHAR(255) NOT NULL,
        rank_prefix VARCHAR(10),
        rank_name   VARCHAR(50),
        rank_order  INTEGER NOT NULL DEFAULT 999,
        is_active   BOOLEAN NOT NULL DEFAULT FALSE,
        is_reserve  BOOLEAN NOT NULL DEFAULT FALSE,
        subgroup    VARCHAR(50),
        on_loa      BOOLEAN NOT NULL DEFAULT FALSE,
        last_seen   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE(guild_id, user_id)
    );
    """

    create_roster_guild_index_query = """
    CREATE INDEX IF NOT EXISTS idx_roster_guild
        ON roster_members (guild_id);
    """

    create_roster_active_index_query = """
    CREATE INDEX IF NOT EXISTS idx_roster_guild_active
        ON roster_members (guild_id) WHERE is_active = TRUE;
    """

    create_roster_reserve_index_query = """
    CREATE INDEX IF NOT EXISTS idx_roster_guild_reserve
        ON roster_members (guild_id) WHERE is_reserve = TRUE;
    """

    # ── Feedback posts table ────────────────────────────────────────────

    create_feedback_posts_table_query = """
    CREATE TABLE IF NOT EXISTS feedback_posts (
        id SERIAL PRIMARY KEY,
        guild_id BIGINT NOT NULL,
        event_date DATE NOT NULL,
        thread_id BIGINT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE(guild_id, event_date)
    );
    """

    create_feedback_posts_index_query = """
    CREATE INDEX IF NOT EXISTS idx_feedback_posts_guild_date
        ON feedback_posts (guild_id, event_date);
    """

    ensure_feedback_channel_id_query = """
    ALTER TABLE schedule_config
        ADD COLUMN IF NOT EXISTS feedback_channel_id BIGINT;
    """

    ensure_events_channel_id_query = """
    ALTER TABLE schedule_config
        ADD COLUMN IF NOT EXISTS events_channel_id BIGINT;
    """

    ensure_events_composition_query = """
    ALTER TABLE events
        ADD COLUMN IF NOT EXISTS composition VARCHAR(100),
        ADD COLUMN IF NOT EXISTS briefing_thread_id BIGINT;
    """

    try:
        await db_connection.execute_command(create_events_table_query)
        await db_connection.execute_command(create_index_query)
        await db_connection.execute_command(create_schedule_config_table_query)
        await db_connection.execute_command(ensure_schedule_config_columns_query)
        await db_connection.execute_command(ensure_log_channel_id_query)
        await db_connection.execute_command(create_mission_polls_table_query)
        await db_connection.execute_command(ensure_links_message_id_query)
        await db_connection.execute_command(create_mission_polls_index_query)
        await db_connection.execute_command(create_mission_polls_end_time_index_query)
        await db_connection.execute_command(create_loa_table_query)
        await db_connection.execute_command(create_loa_guild_active_index_query)
        await db_connection.execute_command(create_loa_user_active_index_query)
        await db_connection.execute_command(create_loa_config_table_query)
        await db_connection.execute_command(create_roster_config_table_query)
        await db_connection.execute_command(create_roster_members_table_query)
        await db_connection.execute_command(create_roster_guild_index_query)
        await db_connection.execute_command(create_roster_active_index_query)
        await db_connection.execute_command(create_roster_reserve_index_query)
        await db_connection.execute_command(create_feedback_posts_table_query)
        await db_connection.execute_command(create_feedback_posts_index_query)
        await db_connection.execute_command(ensure_feedback_channel_id_query)
        await db_connection.execute_command(ensure_events_channel_id_query)
        await db_connection.execute_command(ensure_events_composition_query)
        print("Database tables initialized successfully")
        return True
    except Exception as e:
        print(f"Failed to initialize database: {e}")
        return False