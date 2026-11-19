CREATE TABLE workspaces (
    id uuid PRIMARY KEY, name text NOT NULL CHECK(length(name) BETWEEN 1 AND 160),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE members (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
    name text NOT NULL CHECK(length(name) BETWEEN 1 AND 160),
    role text NOT NULL CHECK(role IN ('admin','operator','viewer')),
    token_hash text NOT NULL UNIQUE, active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace_id,id)
);
CREATE TABLE physical_stores (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
    name text NOT NULL CHECK(length(name) BETWEEN 1 AND 160), address text NOT NULL DEFAULT '',
    timezone text NOT NULL DEFAULT 'Asia/Shanghai', archived boolean NOT NULL DEFAULT false,
    version integer NOT NULL DEFAULT 1 CHECK(version > 0),
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace_id,id)
);
CREATE TABLE operators (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces(id),
    name text NOT NULL CHECK(length(name) BETWEEN 1 AND 160), member_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace_id,id), UNIQUE(workspace_id,member_id),
    FOREIGN KEY(workspace_id,member_id) REFERENCES members(workspace_id,id)
);
CREATE TABLE operator_stores (
    workspace_id uuid NOT NULL, operator_id uuid NOT NULL, physical_store_id uuid NOT NULL,
    PRIMARY KEY(workspace_id,operator_id,physical_store_id),
    FOREIGN KEY(workspace_id,operator_id) REFERENCES operators(workspace_id,id),
    FOREIGN KEY(workspace_id,physical_store_id) REFERENCES physical_stores(workspace_id,id)
);
CREATE TABLE member_store_scopes (
    workspace_id uuid NOT NULL, member_id uuid NOT NULL, physical_store_id uuid NOT NULL,
    PRIMARY KEY(workspace_id,member_id,physical_store_id),
    FOREIGN KEY(workspace_id,member_id) REFERENCES members(workspace_id,id),
    FOREIGN KEY(workspace_id,physical_store_id) REFERENCES physical_stores(workspace_id,id)
);
CREATE TABLE channel_stores (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL, physical_store_id uuid NOT NULL,
    platform text NOT NULL CHECK(platform IN ('meituan','taobao_flash','jd_instant')),
    external_store_id text CHECK(external_store_id ~ '^[A-Za-z0-9_-]{1,128}$'), name text NOT NULL,
    archived boolean NOT NULL DEFAULT false, version integer NOT NULL DEFAULT 1 CHECK(version>0),
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace_id,id),
    UNIQUE(workspace_id,platform,external_store_id),
    UNIQUE(workspace_id,id,platform),
    FOREIGN KEY(workspace_id,physical_store_id) REFERENCES physical_stores(workspace_id,id)
);
CREATE TABLE browser_sessions (
    cookie_id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL,
    platform text NOT NULL, status text NOT NULL DEFAULT 'login_required'
      CHECK(status IN ('login_required','state_saved','identity_unverified','ready','store_mismatch','revoked')),
    session_version integer NOT NULL DEFAULT 0 CHECK(session_version>=0),
    last_verified_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(workspace_id,channel_store_id,cookie_id),
    FOREIGN KEY(workspace_id,channel_store_id,platform) REFERENCES channel_stores(workspace_id,id,platform),
    CHECK(status <> 'ready' OR last_verified_at IS NOT NULL)
);
CREATE TABLE active_session_bindings (
    workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, cookie_id uuid NOT NULL UNIQUE,
    PRIMARY KEY(workspace_id,channel_store_id),
    FOREIGN KEY(workspace_id,channel_store_id,cookie_id)
      REFERENCES browser_sessions(workspace_id,channel_store_id,cookie_id)
);
CREATE TABLE store_dataset_bindings (
    workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, relative_directory text NOT NULL UNIQUE,
    schema_version text NOT NULL DEFAULT 'legacy-v1', created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(workspace_id,channel_store_id),
    FOREIGN KEY(workspace_id,channel_store_id) REFERENCES channel_stores(workspace_id,id)
);
CREATE TABLE agent_instances (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL,
    kind text NOT NULL CHECK(kind IN ('manager','analyst','bidder','customer_service','buyer','merchandiser','store_operator')),
    lifecycle text NOT NULL DEFAULT 'disabled' CHECK(lifecycle IN ('disabled','paused','archived')),
    execution_mode text NOT NULL DEFAULT 'suggest' CHECK(execution_mode='suggest'),
    current_version integer NOT NULL DEFAULT 1 CHECK(current_version>0),
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace_id,channel_store_id,id),
    FOREIGN KEY(workspace_id,channel_store_id) REFERENCES channel_stores(workspace_id,id)
);
CREATE UNIQUE INDEX agent_active_kind ON agent_instances(workspace_id,channel_store_id,kind)
    WHERE lifecycle <> 'archived';
CREATE TABLE agent_config_versions (
    workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL, agent_id uuid NOT NULL,
    version integer NOT NULL CHECK(version>0), config jsonb NOT NULL,
    created_by uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(workspace_id,channel_store_id,agent_id,version),
    FOREIGN KEY(workspace_id,channel_store_id,agent_id) REFERENCES agent_instances(workspace_id,channel_store_id,id),
    FOREIGN KEY(workspace_id,created_by) REFERENCES members(workspace_id,id)
);
CREATE TABLE local_schedules (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL,
    created_by uuid NOT NULL, kind text NOT NULL CHECK(kind='dataset.inspect'),
    enabled boolean NOT NULL DEFAULT false,
    interval_minutes integer NOT NULL CHECK(interval_minutes BETWEEN 5 AND 1440),
    next_due_at timestamptz NOT NULL, version integer NOT NULL DEFAULT 1,
    UNIQUE(workspace_id,channel_store_id,kind),
    FOREIGN KEY(workspace_id,channel_store_id) REFERENCES channel_stores(workspace_id,id),
    FOREIGN KEY(workspace_id,created_by) REFERENCES members(workspace_id,id)
);
CREATE TABLE job_runs (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL, channel_store_id uuid NOT NULL,
    command_id uuid NOT NULL, command_hash text NOT NULL, requested_by uuid NOT NULL,
    kind text NOT NULL CHECK(kind='dataset.inspect'), payload jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed','cancelled')),
    attempt integer NOT NULL DEFAULT 0, cancel_requested boolean NOT NULL DEFAULT false,
    lease_token uuid, lease_until timestamptz, result jsonb, error_code text,
    created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
    UNIQUE(workspace_id,command_id), UNIQUE(workspace_id,channel_store_id,id),
    FOREIGN KEY(workspace_id,channel_store_id) REFERENCES channel_stores(workspace_id,id),
    FOREIGN KEY(workspace_id,requested_by) REFERENCES members(workspace_id,id)
);
CREATE INDEX job_store_time ON job_runs(workspace_id,channel_store_id,created_at DESC);
CREATE TABLE task_outbox (
    run_id uuid PRIMARY KEY REFERENCES job_runs(id), next_publish_at timestamptz NOT NULL DEFAULT now(),
    publish_count integer NOT NULL DEFAULT 0, last_published_at timestamptz
);
CREATE TABLE job_steps (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, workspace_id uuid NOT NULL,
    channel_store_id uuid NOT NULL, run_id uuid NOT NULL, step text NOT NULL, details jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(workspace_id,channel_store_id,run_id) REFERENCES job_runs(workspace_id,channel_store_id,id)
);
CREATE TABLE runtime_heartbeats (
    id text PRIMARY KEY, role text NOT NULL, last_seen_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, workspace_id uuid NOT NULL,
    actor_id uuid NOT NULL, event text NOT NULL, object_id uuid, created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(workspace_id,actor_id) REFERENCES members(workspace_id,id)
);
