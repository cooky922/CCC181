"""simplify user name

Revision ID: 63a898da6aac
Revises: d6a31b8e4c27
Create Date: 2026-12-05 13:48:35.876021

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '63a898da6aac'
down_revision = 'd6a31b8e4c27'
branch_labels = None
depends_on = None


# PostgreSQL Unicode escapes for the whitespace recognized by str.split().
WHITESPACE = r"U&'[\0009-\000D\001C-\0020\0085\00A0\1680\2000-\200A\2028\2029\202F\205F\3000]+'"


def upgrade():
    op.add_column("users", sa.Column("name", sa.String(150), nullable=True))
    op.execute(
        "UPDATE users SET name = btrim(regexp_replace(first_name || ' ' || last_name, "
        + WHITESPACE + ", ' ', 'g'))"
    )
    op.execute("""
        DO $$
        DECLARE
            invalid_id integer;
            conflicting_ids integer[];
        BEGIN
            SELECT id INTO invalid_id FROM users WHERE name = '' ORDER BY id LIMIT 1;
            IF invalid_id IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot simplify names: user ID % has a blank normalized name', invalid_id;
            END IF;

            SELECT array_agg(id ORDER BY id) INTO conflicting_ids
              FROM users
             GROUP BY lower(name)
            HAVING count(*) > 1
             ORDER BY min(id)
             LIMIT 1;
            IF conflicting_ids IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot simplify names: user IDs % share a normalized name', conflicting_ids;
            END IF;
        END;
        $$;
    """)

    op.alter_column("users", "name", existing_type=sa.String(150), nullable=False)
    op.create_check_constraint(
        "ck_users_name",
        "users",
        "name <> '' AND name = btrim(regexp_replace(name, " + WHITESPACE + ", ' ', 'g'))",
    )
    op.create_index("uq_users_name_ci", "users", [sa.text("lower(name)")], unique=True)
    op.drop_constraint("ck_users_first_name", "users", type_="check")
    op.drop_constraint("ck_users_last_name", "users", type_="check")
    op.drop_constraint("uq_users_first_name_last_name", "users", type_="unique")
    op.drop_column("users", "first_name")
    op.drop_column("users", "last_name")


def downgrade():
    # Use the last split that fits the old columns. The original boundary
    # cannot be recovered. A single-word name uses "-" as a last-name placeholder.
    op.add_column("users", sa.Column("first_name", sa.String(60), nullable=True))
    op.add_column("users", sa.Column("last_name", sa.String(60), nullable=True))
    op.execute("""
        WITH split_names AS (
            SELECT id,
                   CASE WHEN length(name) <= 60 AND strpos(name, ' ') = 0
                        THEN ARRAY[name::text, '-']
                        ELSE regexp_match(name, '^(.{1,60}) (.{1,60})$')
                   END AS parts
              FROM users
        )
        UPDATE users
           SET first_name = split_names.parts[1],
               last_name = split_names.parts[2]
          FROM split_names
         WHERE users.id = split_names.id
    """)
    op.execute("""
        DO $$
        DECLARE
            invalid_id integer;
        BEGIN
            SELECT id INTO invalid_id
              FROM users
             WHERE first_name IS NULL OR last_name IS NULL
             ORDER BY id LIMIT 1;
            IF invalid_id IS NOT NULL THEN
                RAISE EXCEPTION 'Cannot downgrade names: user ID % does not fit the old name columns', invalid_id;
            END IF;
        END;
        $$;
    """)

    op.alter_column("users", "first_name", existing_type=sa.String(60), nullable=False)
    op.alter_column("users", "last_name", existing_type=sa.String(60), nullable=False)
    op.create_check_constraint("ck_users_first_name", "users", "length(trim(first_name)) > 0")
    op.create_check_constraint("ck_users_last_name", "users", "length(trim(last_name)) > 0")
    op.create_unique_constraint("uq_users_first_name_last_name", "users", ["first_name", "last_name"])
    op.drop_index("uq_users_name_ci", table_name="users")
    op.drop_constraint("ck_users_name", "users", type_="check")
    op.drop_column("users", "name")
