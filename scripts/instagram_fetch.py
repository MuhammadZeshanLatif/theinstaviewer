import sys
import json
import os
import random

from instagrapi import Client
from instagrapi.exceptions import (
    UserNotFound,
    LoginRequired,
    PrivateError,
    ClientError,
    BadCredentials,
    BadPassword,
    ChallengeRequired,
    FeedbackRequired,
)

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))


def session_file(username):
    return os.path.join(SCRIPTS_DIR, f".session_{username}.json")


def parse_accounts():
    """
    Read accounts from INSTAGRAM_ACCOUNTS=user1:pass1,user2:pass2
    or legacy INSTAGRAM_USERNAME / INSTAGRAM_PASSWORD.
    Returns a shuffled list of (username, password) tuples.
    """
    raw = os.environ.get("INSTAGRAM_ACCOUNTS", "").strip()
    if raw:
        accounts = []
        for entry in raw.split(","):
            entry = entry.strip()
            if ":" in entry:
                u, p = entry.split(":", 1)
                if u.strip() and p.strip():
                    accounts.append((u.strip(), p.strip()))
        random.shuffle(accounts)
        return accounts

    u = os.environ.get("INSTAGRAM_USERNAME", "").strip()
    p = os.environ.get("INSTAGRAM_PASSWORD", "").strip()
    if u and p:
        return [(u, p)]
    return []


def build_client(username, password):
    """
    Returns a logged-in instagrapi Client.
    Uses a cached session file to avoid a full login on every call.
    Only does a real re-login when the session is missing or expired.
    """
    sf  = session_file(username)
    cl  = Client()
    cl.delay_range = [1, 3]

    if os.path.exists(sf):
        try:
            cl.load_settings(sf)
            # Verify the session is still alive without a password login
            cl.get_timeline_feed()
            return cl                          # session valid — done
        except Exception:
            # Session expired — fall through to fresh login below
            try:
                os.remove(sf)
            except OSError:
                pass
            cl = Client()
            cl.delay_range = [1, 3]

    # Fresh login
    cl.login(username, password)
    cl.dump_settings(sf)
    return cl


def get_client():
    """
    Try each account in random order until one logs in successfully.
    Only login failures cause us to try the next account.
    Data-fetch errors are propagated to the caller.
    """
    accounts = parse_accounts()
    if not accounts:
        # No credentials → anonymous (very limited access)
        return Client()

    login_errors = []
    for username, password in accounts:
        try:
            return build_client(username, password)
        except (BadCredentials, BadPassword):
            login_errors.append(f"{username}: bad credentials")
        except (ChallengeRequired, FeedbackRequired) as e:
            login_errors.append(f"{username}: challenge required — {e}")
        except Exception as e:
            login_errors.append(f"{username}: login error — {e}")

    raise RuntimeError(
        "All accounts failed to login:\n" + "\n".join(login_errors)
    )


# ── Media serializer ──────────────────────────────────────────────────────────

def serialize_media(m):
    resources = m.resources or []
    if m.media_type == 8 and resources:
        thumb = str(resources[0].thumbnail_url or resources[0].video_url or "")
    elif m.media_type == 2:
        thumb = str(m.thumbnail_url or m.video_url or "")
    else:
        thumb = str(m.thumbnail_url or "")

    return {
        "shortcode": m.code,
        "url":       thumb,
        "video_url": str(m.video_url) if m.media_type == 2 else None,
        "caption":   (m.caption_text or "")[:200],
        "likes":     m.like_count    or 0,
        "comments":  m.comment_count or 0,
        "date":      m.taken_at.isoformat() if m.taken_at else None,
        "is_video":  m.media_type == 2,
        "type":      {1: "image", 2: "video", 8: "album"}.get(m.media_type, "image"),
    }


# ── Fetch functions ───────────────────────────────────────────────────────────

def fetch_profile(cl, username):
    user  = cl.user_info_by_username(username)
    posts = []
    try:
        posts = [serialize_media(m) for m in cl.user_medias(user.pk, amount=12)]
    except Exception:
        pass

    return {
        "username":        user.username,
        "full_name":       user.full_name,
        "biography":       user.biography or "",
        "followers":       user.follower_count,
        "following":       user.following_count,
        "posts_count":     user.media_count,
        "profile_pic_url": str(user.profile_pic_url or ""),
        "is_private":      user.is_private,
        "is_verified":     user.is_verified,
        "external_url":    str(user.external_url or ""),
        "posts":           posts,
    }


def fetch_posts(cl, username):
    user = cl.user_info_by_username(username)
    return {
        "username": username,
        "posts": [serialize_media(m) for m in cl.user_medias(user.pk, amount=24)],
    }


def fetch_reels(cl, username):
    user = cl.user_info_by_username(username)
    try:
        items = cl.user_clips(user.pk, amount=12)
        return {"username": username, "reels": [serialize_media(m) for m in items]}
    except Exception:
        # Fall back to video posts when clips endpoint fails
        medias = cl.user_medias(user.pk, amount=50)
        reels  = [m for m in medias if m.media_type == 2][:12]
        return {"username": username, "reels": [serialize_media(m) for m in reels]}


def fetch_stories(cl, username):
    user = cl.user_info_by_username(username)
    try:
        items = []
        for s in cl.user_stories(user.pk):
            items.append({
                "url":       str(s.thumbnail_url or s.video_url or ""),
                "video_url": str(s.video_url) if s.media_type == 2 else None,
                "is_video":  s.media_type == 2,
                "date":      s.taken_at.isoformat() if s.taken_at else None,
                "expiry":    s.expiring_at.isoformat()
                             if hasattr(s, "expiring_at") and s.expiring_at else None,
            })
        return {"username": username, "stories": items}
    except LoginRequired:
        return {"error": "Stories require login. Set INSTAGRAM_ACCOUNTS in .env"}


def fetch_highlights(cl, username):
    user = cl.user_info_by_username(username)
    try:
        result = []
        for hl in cl.user_highlights(user.pk):
            items = []
            try:
                for item in cl.highlight_info(hl.pk).items:
                    items.append({
                        "url":      str(item.thumbnail_url or item.video_url or ""),
                        "is_video": item.media_type == 2,
                    })
            except Exception:
                pass
            result.append({
                "title":     hl.title,
                "cover_url": str(hl.cover_media.thumbnail_url or "")
                             if hl.cover_media else "",
                "items":     items,
            })
        return {"username": username, "highlights": result}
    except LoginRequired:
        return {"error": "Highlights require login. Set INSTAGRAM_ACCOUNTS in .env"}


def fetch_by_url(cl, url):
    pk    = cl.media_pk_from_url(url)
    media = cl.media_info(pk)
    return {"media": serialize_media(media)}


DISPATCH = {
    "profile":    fetch_profile,
    "posts":      fetch_posts,
    "reels":      fetch_reels,
    "stories":    fetch_stories,
    "highlights": fetch_highlights,
    "url":        fetch_by_url,
}


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(json.dumps({"error": "Usage: instagram_fetch.py <username> [type]"}))
        sys.exit(1)

    target = sys.argv[1]
    dtype  = sys.argv[2] if len(sys.argv) > 2 else "profile"

    try:
        cl  = get_client()
        fn  = DISPATCH.get(dtype, fetch_profile)
        out = fn(cl, target)
        print(json.dumps(out, default=str))

    except UserNotFound:
        print(json.dumps({"error": f"Profile '{target}' not found"}))
        sys.exit(1)
    except PrivateError:
        print(json.dumps({"error": f"'{target}' is a private account"}))
        sys.exit(1)
    except LoginRequired:
        print(json.dumps({"error": "Login required. Set INSTAGRAM_ACCOUNTS in .env"}))
        sys.exit(1)
    except RuntimeError as e:
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
    except ClientError as e:
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
    except Exception as e:
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
