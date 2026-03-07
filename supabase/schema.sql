


SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;


CREATE SCHEMA IF NOT EXISTS "public";


ALTER SCHEMA "public" OWNER TO "pg_database_owner";


COMMENT ON SCHEMA "public" IS 'standard public schema';


SET default_tablespace = '';

SET default_table_access_method = "heap";


CREATE TABLE IF NOT EXISTS "public"."activities" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "garmin_activity_id" bigint NOT NULL,
    "activity_type" "text",
    "activity_name" "text",
    "start_time" "text",
    "distance" double precision,
    "duration" integer,
    "moving_duration" integer,
    "elevation_gain" double precision,
    "elevation_loss" double precision,
    "average_speed" double precision,
    "max_speed" double precision,
    "calories" integer,
    "average_hr" integer,
    "max_hr" integer,
    "min_hr" integer,
    "activity_training_load" integer,
    "avg_respiration_rate" double precision,
    "weather" "jsonb",
    "hr_zones" "jsonb",
    "laps" "jsonb",
    "moderate_intensity_minutes" integer,
    "vigorous_intensity_minutes" integer,
    "recovery_heart_rate" integer,
    "min_respiration_rate" double precision,
    "max_respiration_rate" double precision,
    "start_stress" double precision,
    "end_stress" double precision,
    "avg_stress" double precision,
    "max_stress" double precision,
    "difference_stress" double precision,
    "avg_power" double precision,
    "max_power" double precision,
    "normalized_power" double precision,
    "training_stress_score" double precision,
    "intensity_factor" double precision,
    "aerobic_training_effect" double precision,
    "anaerobic_training_effect" double precision,
    "training_effect_label" "text",
    "aerobic_training_effect_message" "text",
    "anaerobic_training_effect_message" "text",
    "event_type_key" "text",
    "event_type_id" integer,
    "feel" integer,
    "perceived_effort" integer,
    "subjective_source" "text",
    "subjective_updated_at" timestamp with time zone,
    CONSTRAINT "activities_feel_range" CHECK ((("feel" IS NULL) OR (("feel" >= 1) AND ("feel" <= 5)))),
    CONSTRAINT "activities_perceived_effort_range" CHECK ((("perceived_effort" IS NULL) OR (("perceived_effort" >= 1) AND ("perceived_effort" <= 10)))),
    CONSTRAINT "activities_subjective_source_allowed" CHECK ((("subjective_source" IS NULL) OR ("subjective_source" = ANY (ARRAY['user'::"text", 'garmin'::"text"]))))
);


ALTER TABLE "public"."activities" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."activity_ai_analyses" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "garmin_activity_id" bigint NOT NULL,
    "as_of_date" "text" NOT NULL,
    "prompt_version" "text" NOT NULL,
    "analysis_text" "text" NOT NULL,
    "model" "text",
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."activity_ai_analyses" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."athlete_profiles" (
    "user_id" "text" NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "age" integer,
    "weight_kg" double precision,
    "height_cm" double precision,
    "recent_races" "jsonb" DEFAULT '[]'::"jsonb" NOT NULL,
    "objective" "jsonb" DEFAULT '{}'::"jsonb" NOT NULL,
    "constraints" "jsonb" DEFAULT '{}'::"jsonb" NOT NULL
);


ALTER TABLE "public"."athlete_profiles" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."chat_messages" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "thread_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "role" "text" NOT NULL,
    "content" "text" NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "thumb" "text",
    "thumb_updated_at" timestamp with time zone,
    CONSTRAINT "chat_messages_role_check" CHECK (("role" = ANY (ARRAY['user'::"text", 'assistant'::"text"]))),
    CONSTRAINT "chat_messages_thumb_check" CHECK (("thumb" = ANY (ARRAY['up'::"text", 'down'::"text"])))
);


ALTER TABLE "public"."chat_messages" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."chat_threads" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "title" "text",
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "last_message_at" timestamp with time zone,
    "last_message_preview" "text"
);


ALTER TABLE "public"."chat_threads" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."daily_stats" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "date" "text" NOT NULL,
    "total_steps" integer,
    "total_distance_meters" double precision,
    "resting_heart_rate" integer,
    "sleeping_hours" double precision,
    "average_stress_level" double precision,
    "total_calories" integer,
    "active_calories" integer,
    "bmr_calories" integer,
    "wellness_start_time" "text",
    "wellness_end_time" "text",
    "duration_in_hours" double precision,
    "min_heart_rate" integer,
    "max_heart_rate" integer,
    "max_stress_level" integer,
    "stress_duration_seconds" integer,
    "sleeping_seconds" integer,
    "respiration_average" double precision,
    "respiration_highest" double precision,
    "respiration_lowest" double precision
);


ALTER TABLE "public"."daily_stats" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."extraction_runs" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "athlete_email" "text" NOT NULL,
    "extracted_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "extraction_config" "jsonb" DEFAULT '{}'::"jsonb" NOT NULL,
    "activities_range" integer,
    "metrics_range" integer,
    "is_incremental" boolean DEFAULT false NOT NULL,
    "long_term_range" integer
);


ALTER TABLE "public"."extraction_runs" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."hydration_records" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "date" "text" NOT NULL,
    "goal_liters" double precision,
    "intake_liters" double precision,
    "sweat_loss_liters" double precision
);


ALTER TABLE "public"."hydration_records" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."llm_calls" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "occurred_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "call_name" "text" NOT NULL,
    "model" "text",
    "prompt_version" "text",
    "pricing_version" "text" NOT NULL,
    "latency_ms" integer,
    "input_tokens" integer,
    "output_tokens" integer,
    "total_tokens" integer,
    "cost_usd" numeric(12,6),
    "ok" boolean NOT NULL,
    "error_type" "text",
    "error_message" "text"
);


ALTER TABLE "public"."llm_calls" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."llm_runs" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "occurred_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "kind" "text" NOT NULL,
    "surface" "text" NOT NULL,
    "thread_id" "uuid",
    "user_message_id" "uuid",
    "assistant_message_id" "uuid",
    "garmin_activity_id" bigint,
    "plan_id" "uuid",
    "trends_week_start" "text",
    "trends_week_end" "text",
    "pricing_version" "text" NOT NULL,
    "prompt_version" "text",
    "latency_total_ms" integer,
    "latency_llm_ms" integer,
    "input_tokens" integer,
    "output_tokens" integer,
    "total_tokens" integer,
    "cost_usd" numeric(12,6),
    "ok" boolean NOT NULL,
    "error_type" "text",
    "error_message" "text",
    CONSTRAINT "llm_runs_kind_check" CHECK (("kind" = ANY (ARRAY['chat'::"text", 'activity_analysis'::"text", 'trends_analysis'::"text", 'plan_definition'::"text"]))),
    CONSTRAINT "llm_runs_surface_check" CHECK (("surface" = ANY (ARRAY['coach'::"text", 'activities'::"text", 'trends'::"text", 'plan'::"text"])))
);


ALTER TABLE "public"."llm_runs" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."long_term_training_load_trend" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "date" "text" NOT NULL,
    "chronic_load" double precision
);


ALTER TABLE "public"."long_term_training_load_trend" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."long_term_vo2_max_trend" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "sport" "text" NOT NULL,
    "date" "text" NOT NULL,
    "value" double precision NOT NULL
);


ALTER TABLE "public"."long_term_vo2_max_trend" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."page_views" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "occurred_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "pathname" "text" NOT NULL,
    "search" "text",
    "referrer" "text",
    "session_id" "uuid",
    "user_agent" "text",
    "occurred_local_date" "text",
    "client_tz_offset_minutes" integer
);


ALTER TABLE "public"."page_views" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."physiological_markers" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "resting_heart_rate" integer,
    "vo2_max" double precision,
    "hrv" "jsonb"
);


ALTER TABLE "public"."physiological_markers" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."recovery_indicators" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "date" "text" NOT NULL,
    "sleep_total" double precision,
    "sleep_deep" double precision,
    "sleep_light" double precision,
    "sleep_rem" double precision,
    "sleep_awake" double precision,
    "sleep_overall_score" double precision,
    "sleep_deep_score" double precision,
    "sleep_rem_score" double precision,
    "restless_moments" integer,
    "avg_overnight_hrv" double precision,
    "resting_heart_rate" integer,
    "stress_max_level" integer,
    "stress_avg_level" integer
);


ALTER TABLE "public"."recovery_indicators" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."sync_attempts" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "occurred_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "ok" boolean NOT NULL,
    "force_full" boolean DEFAULT false NOT NULL,
    "run_id" "uuid",
    "is_incremental" boolean,
    "activities_count" integer,
    "error_type" "text",
    "error_message" "text"
);


ALTER TABLE "public"."sync_attempts" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."sync_state" (
    "user_id" "text" NOT NULL,
    "last_activities_sync" "date",
    "last_metrics_sync" "date",
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "last_long_term_sync" "date"
);


ALTER TABLE "public"."sync_state" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."training_load_history" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "date" "text" NOT NULL,
    "daily_load" double precision,
    "acute_ewma" double precision,
    "chronic_ewma" double precision,
    "chronic_uncoupled" double precision,
    "acwr_uncoupled" double precision,
    "log_ratio" double precision,
    "tsb" double precision,
    "ramp_7d" double precision,
    "monotony_7d" double precision,
    "strain_7d" double precision,
    "acute_7d_sum" double precision,
    "chronic_28d_avg" double precision,
    "acwr_7d28d" double precision,
    "acwr_7d28d_uncoupled" double precision
);


ALTER TABLE "public"."training_load_history" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."training_plan_state" (
    "user_id" "text" NOT NULL,
    "current_plan_id" "uuid",
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."training_plan_state" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."training_plans" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "step1_user_inputs" "jsonb" NOT NULL,
    "step2_fitness_assessment" "jsonb" NOT NULL,
    "source_data_snapshot" "jsonb" DEFAULT '{}'::"jsonb" NOT NULL,
    "steps3_8_rationale" "jsonb" DEFAULT '{}'::"jsonb" NOT NULL,
    "training_plan_output" "jsonb" NOT NULL,
    "llm_metadata" "jsonb" DEFAULT '{}'::"jsonb" NOT NULL
);


ALTER TABLE "public"."training_plans" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."training_session_activity_mappings" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "user_id" "text" NOT NULL,
    "plan_id" "uuid" NOT NULL,
    "week_number" integer NOT NULL,
    "day" "text" NOT NULL,
    "session_index" integer DEFAULT 0 NOT NULL,
    "planned_date" "text" NOT NULL,
    "garmin_activity_id" bigint NOT NULL,
    "garmin_activity_name" "text" NOT NULL,
    "source" "text" DEFAULT 'manual'::"text" NOT NULL,
    "created_at" timestamp with time zone DEFAULT "now"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."training_session_activity_mappings" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."training_status" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "vo2_max_value" double precision,
    "vo2_max_date" "text",
    "acute_load" double precision,
    "chronic_load" double precision,
    "acwr" double precision
);


ALTER TABLE "public"."training_status" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."user_preferences" (
    "user_id" "text" NOT NULL,
    "include_trail_running" boolean DEFAULT true NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "now"() NOT NULL
);


ALTER TABLE "public"."user_preferences" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."user_profiles" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "gender" "text",
    "weight" double precision,
    "height" double precision,
    "birth_date" "text",
    "activity_level" "text",
    "vo2max_running" double precision,
    "lactate_threshold_speed" double precision,
    "lactate_threshold_heart_rate" integer,
    "sleep_time" "text",
    "wake_time" "text",
    "vo2max_cycling" double precision,
    "ftp_auto_detected" boolean,
    "available_training_days" "jsonb",
    "preferred_long_training_days" "jsonb",
    "race_time_predictions" "jsonb",
    "race_time_predictions_updated_at" timestamp with time zone
);


ALTER TABLE "public"."user_profiles" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."vo2_max_history" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "sport" "text" NOT NULL,
    "date" "text" NOT NULL,
    "value" double precision NOT NULL
);


ALTER TABLE "public"."vo2_max_history" OWNER TO "postgres";


CREATE TABLE IF NOT EXISTS "public"."weight_records" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "run_id" "uuid" NOT NULL,
    "user_id" "text" NOT NULL,
    "date" "text" NOT NULL,
    "weight_kg" double precision,
    "source" "text"
);


ALTER TABLE "public"."weight_records" OWNER TO "postgres";


ALTER TABLE ONLY "public"."activities"
    ADD CONSTRAINT "activities_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."activities"
    ADD CONSTRAINT "activities_user_id_garmin_activity_id_key" UNIQUE ("user_id", "garmin_activity_id");



ALTER TABLE ONLY "public"."activity_ai_analyses"
    ADD CONSTRAINT "activity_ai_analyses_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."activity_ai_analyses"
    ADD CONSTRAINT "activity_ai_analyses_user_id_garmin_activity_id_as_of_date__key" UNIQUE ("user_id", "garmin_activity_id", "as_of_date", "prompt_version");



ALTER TABLE ONLY "public"."athlete_profiles"
    ADD CONSTRAINT "athlete_profiles_pkey" PRIMARY KEY ("user_id");



ALTER TABLE ONLY "public"."chat_messages"
    ADD CONSTRAINT "chat_messages_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."chat_threads"
    ADD CONSTRAINT "chat_threads_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."daily_stats"
    ADD CONSTRAINT "daily_stats_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."daily_stats"
    ADD CONSTRAINT "daily_stats_user_id_date_key" UNIQUE ("user_id", "date");



ALTER TABLE ONLY "public"."extraction_runs"
    ADD CONSTRAINT "extraction_runs_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."hydration_records"
    ADD CONSTRAINT "hydration_records_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."hydration_records"
    ADD CONSTRAINT "hydration_records_user_id_date_key" UNIQUE ("user_id", "date");



ALTER TABLE ONLY "public"."llm_calls"
    ADD CONSTRAINT "llm_calls_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."llm_runs"
    ADD CONSTRAINT "llm_runs_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."long_term_training_load_trend"
    ADD CONSTRAINT "long_term_training_load_trend_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."long_term_training_load_trend"
    ADD CONSTRAINT "long_term_training_load_trend_user_id_date_key" UNIQUE ("user_id", "date");



ALTER TABLE ONLY "public"."long_term_vo2_max_trend"
    ADD CONSTRAINT "long_term_vo2_max_trend_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."long_term_vo2_max_trend"
    ADD CONSTRAINT "long_term_vo2_max_trend_user_id_sport_date_key" UNIQUE ("user_id", "sport", "date");



ALTER TABLE ONLY "public"."page_views"
    ADD CONSTRAINT "page_views_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."physiological_markers"
    ADD CONSTRAINT "physiological_markers_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."physiological_markers"
    ADD CONSTRAINT "physiological_markers_user_id_key" UNIQUE ("user_id");



ALTER TABLE ONLY "public"."recovery_indicators"
    ADD CONSTRAINT "recovery_indicators_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."recovery_indicators"
    ADD CONSTRAINT "recovery_indicators_user_id_date_key" UNIQUE ("user_id", "date");



ALTER TABLE ONLY "public"."sync_attempts"
    ADD CONSTRAINT "sync_attempts_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."sync_state"
    ADD CONSTRAINT "sync_state_pkey" PRIMARY KEY ("user_id");



ALTER TABLE ONLY "public"."training_load_history"
    ADD CONSTRAINT "training_load_history_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."training_load_history"
    ADD CONSTRAINT "training_load_history_user_id_date_key" UNIQUE ("user_id", "date");



ALTER TABLE ONLY "public"."training_plan_state"
    ADD CONSTRAINT "training_plan_state_pkey" PRIMARY KEY ("user_id");



ALTER TABLE ONLY "public"."training_plans"
    ADD CONSTRAINT "training_plans_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."training_session_activity_mappings"
    ADD CONSTRAINT "training_session_activity_map_user_id_plan_id_garmin_activi_key" UNIQUE ("user_id", "plan_id", "garmin_activity_id");



ALTER TABLE ONLY "public"."training_session_activity_mappings"
    ADD CONSTRAINT "training_session_activity_map_user_id_plan_id_week_number_d_key" UNIQUE ("user_id", "plan_id", "week_number", "day", "session_index");



ALTER TABLE ONLY "public"."training_session_activity_mappings"
    ADD CONSTRAINT "training_session_activity_mappings_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."training_status"
    ADD CONSTRAINT "training_status_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."training_status"
    ADD CONSTRAINT "training_status_user_id_key" UNIQUE ("user_id");



ALTER TABLE ONLY "public"."user_preferences"
    ADD CONSTRAINT "user_preferences_pkey" PRIMARY KEY ("user_id");



ALTER TABLE ONLY "public"."user_profiles"
    ADD CONSTRAINT "user_profiles_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."user_profiles"
    ADD CONSTRAINT "user_profiles_user_id_key" UNIQUE ("user_id");



ALTER TABLE ONLY "public"."vo2_max_history"
    ADD CONSTRAINT "vo2_max_history_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."vo2_max_history"
    ADD CONSTRAINT "vo2_max_history_user_id_sport_date_key" UNIQUE ("user_id", "sport", "date");



ALTER TABLE ONLY "public"."weight_records"
    ADD CONSTRAINT "weight_records_pkey" PRIMARY KEY ("id");



ALTER TABLE ONLY "public"."weight_records"
    ADD CONSTRAINT "weight_records_user_id_date_key" UNIQUE ("user_id", "date");



CREATE INDEX "idx_activities_event_type" ON "public"."activities" USING "btree" ("user_id", "event_type_key");



CREATE INDEX "idx_activities_start_time" ON "public"."activities" USING "btree" ("user_id", "start_time");



CREATE INDEX "idx_activities_type" ON "public"."activities" USING "btree" ("user_id", "activity_type");



CREATE INDEX "idx_activities_user" ON "public"."activities" USING "btree" ("user_id");



CREATE INDEX "idx_activity_ai_analyses_user_activity" ON "public"."activity_ai_analyses" USING "btree" ("user_id", "garmin_activity_id");



CREATE INDEX "idx_activity_ai_analyses_user_asof" ON "public"."activity_ai_analyses" USING "btree" ("user_id", "as_of_date");



CREATE INDEX "idx_chat_messages_thread_created" ON "public"."chat_messages" USING "btree" ("thread_id", "created_at");



CREATE INDEX "idx_chat_messages_user_thread" ON "public"."chat_messages" USING "btree" ("user_id", "thread_id");



CREATE INDEX "idx_chat_threads_user_updated" ON "public"."chat_threads" USING "btree" ("user_id", "updated_at" DESC);



CREATE INDEX "idx_daily_stats_user_date" ON "public"."daily_stats" USING "btree" ("user_id", "date");



CREATE INDEX "idx_extraction_runs_user" ON "public"."extraction_runs" USING "btree" ("user_id");



CREATE INDEX "idx_recovery_user_date" ON "public"."recovery_indicators" USING "btree" ("user_id", "date");



CREATE INDEX "idx_training_load_user_date" ON "public"."training_load_history" USING "btree" ("user_id", "date");



CREATE INDEX "idx_training_plans_user_created" ON "public"."training_plans" USING "btree" ("user_id", "created_at" DESC);



CREATE INDEX "idx_ts_activity_mappings_user_plan" ON "public"."training_session_activity_mappings" USING "btree" ("user_id", "plan_id");



CREATE INDEX "idx_ts_activity_mappings_user_plan_date" ON "public"."training_session_activity_mappings" USING "btree" ("user_id", "plan_id", "planned_date");



CREATE INDEX "idx_ts_activity_mappings_user_plan_week" ON "public"."training_session_activity_mappings" USING "btree" ("user_id", "plan_id", "week_number");



CREATE INDEX "idx_user_preferences_updated_at" ON "public"."user_preferences" USING "btree" ("updated_at" DESC);



CREATE INDEX "idx_vo2_history_user" ON "public"."vo2_max_history" USING "btree" ("user_id", "sport");



CREATE INDEX "llm_calls_run_idx" ON "public"."llm_calls" USING "btree" ("run_id");



CREATE INDEX "llm_calls_user_call_time_idx" ON "public"."llm_calls" USING "btree" ("user_id", "call_name", "occurred_at" DESC);



CREATE INDEX "llm_calls_user_time_idx" ON "public"."llm_calls" USING "btree" ("user_id", "occurred_at" DESC);



CREATE INDEX "llm_runs_user_activity_time_idx" ON "public"."llm_runs" USING "btree" ("user_id", "garmin_activity_id", "occurred_at" DESC);



CREATE INDEX "llm_runs_user_kind_time_idx" ON "public"."llm_runs" USING "btree" ("user_id", "kind", "occurred_at" DESC);



CREATE INDEX "llm_runs_user_plan_time_idx" ON "public"."llm_runs" USING "btree" ("user_id", "plan_id", "occurred_at" DESC);



CREATE INDEX "llm_runs_user_time_idx" ON "public"."llm_runs" USING "btree" ("user_id", "occurred_at" DESC);



CREATE INDEX "llm_runs_user_trends_end_time_idx" ON "public"."llm_runs" USING "btree" ("user_id", "trends_week_end", "occurred_at" DESC);



CREATE INDEX "page_views_user_local_date_idx" ON "public"."page_views" USING "btree" ("user_id", "occurred_local_date");



CREATE INDEX "page_views_user_path_time_idx" ON "public"."page_views" USING "btree" ("user_id", "pathname", "occurred_at" DESC);



CREATE INDEX "page_views_user_time_idx" ON "public"."page_views" USING "btree" ("user_id", "occurred_at" DESC);



CREATE INDEX "sync_attempts_user_ok_time_idx" ON "public"."sync_attempts" USING "btree" ("user_id", "ok", "occurred_at" DESC);



CREATE INDEX "sync_attempts_user_time_idx" ON "public"."sync_attempts" USING "btree" ("user_id", "occurred_at" DESC);



ALTER TABLE ONLY "public"."activities"
    ADD CONSTRAINT "activities_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."daily_stats"
    ADD CONSTRAINT "daily_stats_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."hydration_records"
    ADD CONSTRAINT "hydration_records_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."long_term_training_load_trend"
    ADD CONSTRAINT "long_term_training_load_trend_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."long_term_vo2_max_trend"
    ADD CONSTRAINT "long_term_vo2_max_trend_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."physiological_markers"
    ADD CONSTRAINT "physiological_markers_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."recovery_indicators"
    ADD CONSTRAINT "recovery_indicators_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."training_load_history"
    ADD CONSTRAINT "training_load_history_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."training_plan_state"
    ADD CONSTRAINT "training_plan_state_current_plan_id_fkey" FOREIGN KEY ("current_plan_id") REFERENCES "public"."training_plans"("id") ON DELETE SET NULL;



ALTER TABLE ONLY "public"."training_status"
    ADD CONSTRAINT "training_status_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."user_profiles"
    ADD CONSTRAINT "user_profiles_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."vo2_max_history"
    ADD CONSTRAINT "vo2_max_history_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



ALTER TABLE ONLY "public"."weight_records"
    ADD CONSTRAINT "weight_records_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "public"."extraction_runs"("id") ON DELETE CASCADE;



