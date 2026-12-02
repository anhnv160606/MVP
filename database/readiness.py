"""Read-only deployment checks; never print credentials or create remote data."""

from config.settings import Settings
from database.supabase_client import get_supabase_client

REQUIRED_TABLES = {
    "projects": "id,name",
    "project_files": "id,project_id,file_kind,bucket,object_path,sha256,status",
    "project_state": "project_id,phase,state_revision",
    "stage_states": "project_id,stage,status,draft_version,approved_version",
    "design_revisions": "project_id,stage,plan_id,version,review_status",
    "artifacts": "id,project_id,stage,kind,status,file_id",
    "pipeline_events": "project_id,run_id,seq,type,payload",
    "change_proposals": "id,project_id,status",
    "questionnaire_revisions": "project_id,revision,snapshot",
}
REQUIRED_BUCKETS = ("ifc-files", "artifacts")


def check_backend(settings: Settings, *, client=None) -> dict:
    """Verify server-key format, visible schema columns and bucket access.

    A successful check does not test INSERT grants, triggers or file upload.
    """
    if not settings.supabase_server_key_configured:
        return {
            "status": "incomplete",
            "checks": [
                {
                    "resource": "SUPABASE_KEY",
                    "status": "failed",
                    "message": "Use a backend sb_secret_ key or legacy service_role JWT, not a publishable/anon key.",
                }
            ],
        }
    client = client or get_supabase_client(settings)
    checks = []
    for table, columns in REQUIRED_TABLES.items():
        try:
            client.table(table).select(columns).limit(0).execute()
            checks.append({"resource": table, "status": "ok"})
        except Exception as error:
            checks.append(
                {
                    "resource": table,
                    "status": "failed",
                    "error_code": getattr(error, "code", type(error).__name__),
                    "message": "Verify migrations, schema cache and service_role grants.",
                }
            )
    for bucket in REQUIRED_BUCKETS:
        try:
            client.storage.from_(bucket).list("")
            checks.append({"resource": bucket, "status": "ok"})
        except Exception as error:
            checks.append(
                {
                    "resource": bucket,
                    "status": "failed",
                    "error_code": getattr(error, "code", type(error).__name__),
                    "message": "Verify the private bucket exists and the server key can access it.",
                }
            )
    return {
        "status": "ok" if all(c["status"] == "ok" for c in checks) else "incomplete",
        "scope": "read_only; database writes and upload are not tested",
        "checks": checks,
    }
