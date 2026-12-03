"""One interactive enrollment for the Windows scheduler's read-only Drive ADC."""
import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .drive_sync import SCOPE

class EnrollmentError(ValueError):
    """A credential-free message safe to show the operator."""


def _inside_git(path):
    return any((directory / ".git").exists() for directory in path.parents)


def adc_path():
    profile = Path.home().resolve()
    if os.name == "nt":
        default = profile / ".bizmath" / "google"
    else:
        default = profile / ".config/gcloud"
    directory = Path(os.environ.get("CLOUDSDK_CONFIG", default)).absolute()
    path = directory / "application_default_credentials.json"
    if (not directory.is_relative_to(profile) or directory != directory.resolve() or path != path.resolve()
            or _inside_git(path)):
        raise EnrollmentError("ADC must be in a private scheduler profile outside Git")
    override = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if override and Path(override).resolve() != path:
        raise EnrollmentError("Another credential overrides the scheduler ADC; use the intended Windows profile")
    return path


def enroll(client_file, *, renew=False, replace_client=False, folders=()):
    from google.auth.transport.requests import AuthorizedSession, Request
    from .drive_sync import API, FOLDER, approved_root
    if replace_client and (len(set(folders))!=2 or not all(approved_root(f) for f in folders)):
        raise EnrollmentError("Replacement requires the two approved folder IDs from local pipeline configuration")
    from google_auth_oauthlib.flow import InstalledAppFlow

    client_file = Path(client_file).expanduser().absolute()
    if not client_file.is_file() or client_file != client_file.resolve() or _inside_git(client_file):
        raise EnrollmentError("Select the original Desktop Client JSON outside Git")
    config = json.loads(client_file.read_bytes())
    client = config.get("installed", {})
    if (not client.get("client_id", "").endswith(".apps.googleusercontent.com") or not client.get("client_secret")
            or client.get("auth_uri") not in {"https://accounts.google.com/o/oauth2/auth",
                                              "https://accounts.google.com/o/oauth2/v2/auth"}
            or client.get("token_uri") != "https://oauth2.googleapis.com/token"):
        raise EnrollmentError("Expected a Google OAuth Desktop Client with official endpoints")
    target = adc_path()
    original = target.read_bytes() if target.is_file() else None
    if original is not None:
        prior = json.loads(original)
        if prior.get("type") != "authorized_user" or (prior.get("client_id") != client["client_id"] and not replace_client):
            raise EnrollmentError("This profile already contains another ADC client")
        if not renew and not replace_client:
            raise EnrollmentError("This client is already configured; explicit --renew starts fresh consent")
    flow = InstalledAppFlow.from_client_config({"installed": client}, scopes=[SCOPE], autogenerate_code_verifier=True)
    creds = flow.run_local_server(host="127.0.0.1", bind_addr="127.0.0.1", port=0, timeout_seconds=600,
                                  authorization_prompt_message=None, prompt="consent", access_type="offline",
                                  success_message="Authorization received. You can return to BIZMATH.")
    granted = flow.oauth2session.token.get("scope", [SCOPE])
    if isinstance(granted, str):
        granted = granted.split()
    if not creds.refresh_token or set(granted) != {SCOPE}:
        raise EnrollmentError("An offline grant for exactly the Drive read-only scope is required")
    creds.refresh(Request())
    if creds.granted_scopes and set(creds.granted_scopes) != {SCOPE}:
        raise EnrollmentError("Unexpected scope after credential refresh")
    verified_roots=0
    if folders:
        with AuthorizedSession(creds) as session:
            for folder in folders:
                response=session.get(API+"/"+folder,params={"fields":"id,mimeType,trashed","supportsAllDrives":"true"},
                                     timeout=(8,20),allow_redirects=False)
                if response.status_code!=200:
                    raise EnrollmentError(f"Approved Drive folder returned HTTP {response.status_code}. Existing ADC retained.")
                item=response.json()
                if item.get("id")!=folder or item.get("mimeType")!=FOLDER or item.get("trashed"):
                    raise EnrollmentError("Approved Drive root did not validate. Existing ADC retained.")
                verified_roots+=1
    payload = {"type": "authorized_user", "client_id": client["client_id"], "client_secret": client["client_secret"],
               "refresh_token": creds.refresh_token, "scopes": [SCOPE], "token_uri": client["token_uri"]}
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False, mode="w", encoding="utf8") as stream:
            temp = Path(stream.name)
            json.dump(payload, stream)
            stream.flush()
            os.fsync(stream.fileno())
        if target != target.resolve():
            raise EnrollmentError("ADC destination changed during enrollment")
        if original is None:
            os.link(temp, target)  # Atomic creation, refuses to overwrite a concurrent enrollment.
        elif target.read_bytes() == original:
            os.replace(temp, target)
        else:
            raise EnrollmentError("ADC changed while consent was in progress")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return {"status": "ENROLLED", "refresh_verified": True, "scope": SCOPE, "verified_roots":verified_roots}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-file", type=Path, default=os.environ.get("BIZMATH_GOOGLE_DESKTOP_CLIENT"))
    parser.add_argument("--renew", action="store_true")
    parser.add_argument("--replace-client",action="store_true",help="Replace local desktop client after fresh consent and both folder checks")
    parser.add_argument("--data-dir",type=Path,default=Path("data"))
    args = parser.parse_args()
    if not args.client_file:
        parser.error("Provide the path to the Desktop Client JSON")
    try:
        folders=json.loads((args.data_dir/"raw/pipeline/config.json").read_bytes()).get("drive_folder_ids",[]) if args.replace_client else ()
        result = enroll(args.client_file, renew=args.renew,replace_client=args.replace_client,folders=folders)
    except Exception as exc:
        # OAuth exceptions can contain a code, a token response or a callback URL.
        message = (str(exc) if isinstance(exc, EnrollmentError) else
                   "Enrollment did not finish. Check consent and the Desktop Client configuration.")
        print(f"{type(exc).__name__}: {message}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
