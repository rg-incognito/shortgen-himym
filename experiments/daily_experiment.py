"""
Daily experiment analytics engine for the HIMYM shorts channel.

Fetches current view counts, compares treatment vs control period,
decides whether to conclude the current experiment and what to change next.

Output: experiments/today_output.json  (read by Claude cron to take action)
        experiments/snapshots.json     (appended daily — view-count time series)
"""
import json
import os
import sys
import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

TOKEN_FILE      = os.path.join(ROOT, 'yt_token.json')
CONFIG_FILE     = os.path.join(ROOT, 'experiments', 'config.json')
SNAPSHOTS_FILE  = os.path.join(ROOT, 'experiments', 'snapshots.json')
OUTPUT_FILE     = os.path.join(ROOT, 'experiments', 'today_output.json')

MATURE_DAYS = 5      # only use videos at least this old for stable view counts
MIN_VIDEOS  = 10     # min treatment videos before concluding an experiment
MIN_DAYS    = 7      # min calendar days before concluding


def _build_svc():
    raw   = open(TOKEN_FILE, encoding='utf-8-sig').read()
    info  = json.loads(raw)
    scopes = info.get('scopes') or ['https://www.googleapis.com/auth/youtube']
    creds = Credentials.from_authorized_user_info(info, scopes)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN_FILE, 'w') as f:
            f.write(creds.to_json())
    return build('youtube', 'v3', credentials=creds)


def fetch_videos(svc, max_results=100):
    ch = svc.channels().list(part='contentDetails', mine=True).execute()
    uploads_id = ch['items'][0]['contentDetails']['relatedPlaylists']['uploads']

    items, page_token = [], None
    while len(items) < max_results:
        kw = dict(part='snippet', playlistId=uploads_id,
                  maxResults=min(50, max_results - len(items)))
        if page_token:
            kw['pageToken'] = page_token
        r = svc.playlistItems().list(**kw).execute()
        items.extend(r['items'])
        page_token = r.get('nextPageToken')
        if not page_token:
            break

    ids = [i['snippet']['resourceId']['videoId'] for i in items]
    details = {}
    for i in range(0, len(ids), 50):
        r = svc.videos().list(
            part='snippet,statistics,status', id=','.join(ids[i:i+50])
        ).execute()
        for v in r['items']:
            details[v['id']] = v
    return details


def _median(values):
    if not values:
        return 0
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) // 2


def _age_days(published_at):
    t = datetime.datetime.fromisoformat(published_at.replace('Z', '+00:00'))
    return (datetime.datetime.now(datetime.timezone.utc) - t).days


def analyze(videos, config):
    today    = datetime.date.today().isoformat()
    exp      = next(e for e in config['experiments'] if e['id'] == config['current'])
    exp_start = datetime.date.fromisoformat(exp['started']) if exp.get('started') else None
    baseline  = config['baseline']

    # Bucket videos
    control_views, treatment_views = [], []
    all_public = []

    for vid, d in videos.items():
        if d.get('status', {}).get('privacyStatus') != 'public':
            continue
        pub  = d['snippet'].get('publishedAt', '')
        if not pub:
            continue
        age  = _age_days(pub)
        views = int(d.get('statistics', {}).get('viewCount', 0))
        pub_date = datetime.date.fromisoformat(pub[:10])
        all_public.append({
            'vid': vid,
            'title': d['snippet'].get('title', '')[:70],
            'published': pub,
            'age_days': age,
            'views': views,
        })
        if age < MATURE_DAYS:
            continue
        if exp_start and pub_date >= exp_start:
            treatment_views.append(views)
        elif pub_date < datetime.date.fromisoformat('2026-11-27'):
            # Pre-slot-change control period (23:00 UTC, before Nov 27)
            pass  # skip — this was already the "good" time, not control
        else:
            # Nov 27 - Dec 6 control window (00:00/02:00 UTC)
            control_views.append(views)

    # Sort for top video
    all_public.sort(key=lambda x: x['views'], reverse=True)
    top = all_public[0] if all_public else {}

    days_running = (datetime.date.today() - exp_start).days if exp_start else 0
    t_med = _median(treatment_views)
    c_med = _median(control_views) if control_views else baseline['median_views_5d']
    lift  = round((t_med - c_med) / c_med * 100, 1) if (c_med and treatment_views) else None

    sufficient = (len(treatment_views) >= MIN_VIDEOS and days_running >= MIN_DAYS)

    # Decide action
    action     = 'none'
    conclusion = None
    next_exp   = None

    if sufficient and lift is not None:
        if lift >= 15:
            conclusion = f'SUCCESS: +{lift}% lift. Keep change.'
            action     = 'conclude_success'
        elif lift <= -10:
            conclusion = f'FAILURE: {lift}% lift. Revert change.'
            action     = 'conclude_failure'
        else:
            conclusion = f'INCONCLUSIVE: {lift}% lift. Too noisy to decide — extend by 5 more videos.'

        if action in ('conclude_success', 'conclude_failure'):
            queued = [e for e in config['experiments'] if e['status'] == 'queued']
            if queued:
                next_exp = queued[0]['id']
                action   = f'{action}|start_{next_exp}'

    lift_str = f'{lift:+.1f}% lift' if lift is not None else 'no mature treatment data yet'
    summary = (
        f"{exp['id']} ({exp['name']}): {days_running}d running, "
        f"{len(treatment_views)} mature treatment videos. "
        f"Treatment median {t_med:,} vs control {c_med:,} = {lift_str}. "
        f"{'Sufficient data.' if sufficient else f'Need {max(0, MIN_VIDEOS - len(treatment_views))} more mature videos or {max(0, MIN_DAYS - days_running)} more days.'}"
    )
    if conclusion:
        summary += f' Conclusion: {conclusion}'

    out = {
        'date':                   today,
        'current_exp':            exp['id'],
        'exp_name':               exp['name'],
        'days_running':           days_running,
        'treatment_videos_total': len([v for v in all_public
                                       if exp_start and
                                       datetime.date.fromisoformat(v['published'][:10]) >= exp_start]),
        'treatment_videos_mature': len(treatment_views),
        'control_videos_mature':  len(control_views),
        'treatment_median':       t_med,
        'control_median':         c_med,
        'lift_pct':               lift,
        'sufficient_data':        sufficient,
        'conclusion':             conclusion,
        'action':                 action,
        'next_exp':               next_exp,
        'summary':                summary,
        'top_video':              top,
        'recent_10':              all_public[:10],
    }
    return out


def save_snapshot(videos, today):
    snaps = {}
    if os.path.exists(SNAPSHOTS_FILE):
        with open(SNAPSHOTS_FILE) as f:
            snaps = json.load(f)
    snaps[today] = {
        vid: {
            'views': int(d.get('statistics', {}).get('viewCount', 0)),
            'title': d['snippet'].get('title', '')[:70],
            'published': d['snippet'].get('publishedAt', ''),
            'privacy': d.get('status', {}).get('privacyStatus', ''),
        }
        for vid, d in videos.items()
        if d.get('status', {}).get('privacyStatus') == 'public'
    }
    with open(SNAPSHOTS_FILE, 'w') as f:
        json.dump(snaps, f, indent=2)
    print(f'  Snapshot saved: {len(snaps[today])} public videos')


def velocity_report(snaps):
    """Views gained per video in the last 24h (from yesterday's snapshot)."""
    days = sorted(snaps.keys())
    if len(days) < 2:
        return {}
    today_key, prev_key = days[-1], days[-2]
    today_data, prev_data = snaps[today_key], snaps[prev_key]
    gains = {}
    for vid, d in today_data.items():
        prev = prev_data.get(vid, {}).get('views', 0)
        gains[vid] = {
            'title': d['title'],
            'views_gained_24h': d['views'] - prev,
            'total_views': d['views'],
            'published': d['published'],
        }
    return dict(sorted(gains.items(), key=lambda x: x[1]['views_gained_24h'], reverse=True)[:10])


def main():
    print('=== HIMYM Daily Experiment Run ===')
    with open(CONFIG_FILE) as f:
        config = json.load(f)

    print(f'  Current experiment: {config["current"]}')
    svc = _build_svc()
    print('  Fetching videos...')
    videos = fetch_videos(svc, max_results=100)
    print(f'  Fetched {len(videos)} videos')

    today = datetime.date.today().isoformat()
    save_snapshot(videos, today)

    if os.path.exists(SNAPSHOTS_FILE):
        with open(SNAPSHOTS_FILE) as f:
            snaps = json.load(f)
        vel = velocity_report(snaps)
    else:
        vel = {}

    out = analyze(videos, config)
    out['top_gainers_24h'] = vel

    with open(OUTPUT_FILE, 'w') as f:
        json.dump(out, f, indent=2)

    print(f'\n{out["summary"]}')
    if vel:
        print('\nTop gainers (last 24h):')
        for vid, v in list(vel.items())[:5]:
            print(f'  +{v["views_gained_24h"]:,} views | {v["title"]}')

    print(f'\nAction: {out["action"]}')
    print(f'Output written to experiments/today_output.json')
    return out


if __name__ == '__main__':
    main()
