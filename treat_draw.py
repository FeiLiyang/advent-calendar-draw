"""
Advent Calendar Draw - runs every year, but only if #general votes for it.

Yearly cycle (Melbourne time; each run is started at ~9:44 by cron-job.org):
  Second-last Monday before 1 Dec   Post the poll:
                                       :robot_face:     Yes! Summon the bot!
                                       :x:              No game this year, ask again next year
                                       :no_entry_sign:  Never ask again
  Last Monday before 1 Dec          Count the votes (most votes wins; a tie means
                                    "not this year") and announce the result.
                                       yes   -> game is ON this December
                                       no    -> off this year, poll again next year
                                       never -> off for good: the workflow switches itself off
  1-24 Dec, weekdays                If ON: draw today's winner from everyone who reacted
                                    :peter_mac: or an outside-event emoji (:unimelb:, :abacbs:, :wehi:,
                                    :combine_logo:) to Slackbot's 8am check-in. If there's no
                                    one, draw from today's :house: people.
  1-24 Dec, Sat & Sun               If ON: draw from everyone who reacted :peter_mac:/events Mon-Fri
                                    that week and hasn't won yet that week. If they've all
                                    won, draw from that week's :house: people who haven't won.
                                    If everyone has won, draw from everyone again.
  25 Dec                            If ON: post "Merry Christmas".

No database needed: the bot finds its own poll / announcement messages in
the channel history to know what was decided.

Env vars:
  SLACK_BOT_TOKEN   xoxb-... token of the Slack app
  SLACK_CHANNEL_ID  ID of #general (e.g. C01234567)
  MODE              auto (default) | draw | poll
                      auto = do whatever today's date calls for (used by cron-job.org)
                      draw = draw a winner now, ignoring date/time (manual)
                      poll = post the poll now (manual)
  TEST_DATE         optional, e.g. 2027-11-22: pretend it's 9:45am on that date.
                    In test mode the bot looks at the last 7 days of real messages,
                    and a "never" vote does NOT switch the workflow off.
  TEST_CHANNEL_ID   optional: post to this channel instead of SLACK_CHANNEL_ID
"""
import datetime
import os
import random
import re
import sys
import zoneinfo

from slack_sdk import WebClient

TZ = zoneinfo.ZoneInfo("Australia/Melbourne")    # all dates/times are Melbourne time
EMOJI = "peter_mac"                               # check-in reaction for working at Peter Mac
HOME_EMOJI = "house"                               # check-in reaction for working from home
EVENT_EMOJIS = ["unimelb", "abacbs", "combine_logo", "wehi"]   # check-in reactions for outside events
CHECKIN_TEXT = "Where are you working from today?"
YES, NO, NEVER = "robot_face", "x", "no_entry_sign"   # poll reactions
POLL_MARKER = "Shall we run the Advent Calendar Draw this year?"
ON_MARKER = "Advent Calendar Draw is ON"
SKIP_VOTE_YEARS = {2026}                          # years already agreed without a poll
WINDOW_START, WINDOW_END = datetime.time(9, 30), datetime.time(10, 0)   # run only 9:30-9:59

client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
channel = os.environ.get("TEST_CHANNEL_ID") or os.environ["SLACK_CHANNEL_ID"]
me = client.auth_test()
real_now = datetime.datetime.now(TZ)
TEST_DATE = os.environ.get("TEST_DATE")
if TEST_DATE:
    now = datetime.datetime.combine(datetime.date.fromisoformat(TEST_DATE), datetime.time(9, 45), TZ)
    print(f"TEST MODE: pretending it is {now:%a %d %b %Y %H:%M} in channel {channel}")
else:
    now = real_now
today = now.date()
year = today.year
D = datetime.date
DAY = datetime.timedelta(days=1)


def last_monday_before_dec1(y):
    d = D(y, 12, 1) - DAY
    while d.weekday() != 0:  # 0 = Monday
        d -= DAY
    return d


RESULT_DAY = last_monday_before_dec1(year)        # e.g. Mon 29 Nov 2027
POLL_DAY = RESULT_DAY - 7 * DAY                   # e.g. Mon 22 Nov 2027


def at_midnight(d):
    return datetime.datetime.combine(d, datetime.time(), TZ).timestamp()


def post(text, **kwargs):
    client.chat_postMessage(channel=channel, text=text, **kwargs)
    print(text)


def find_messages(start, end, marker, from_bot=True):
    """All messages between two dates (end exclusive) containing `marker`, newest first."""
    oldest, latest = at_midnight(start), at_midnight(end)
    if TEST_DATE:  # in test mode, search the real last 7 days instead of the pretend dates
        oldest, latest = (real_now - 7 * DAY).timestamp(), real_now.timestamp() + 60
    found = []
    for page in client.conversations_history(
        channel=channel, oldest=str(oldest), latest=str(latest), limit=200
    ):
        for m in page["messages"]:
            mine = m.get("user") == me["user_id"] or m.get("bot_id") == me.get("bot_id")
            if marker in m.get("text", "") and (mine or not from_bot):
                found.append(m)
    return found


def find_message(start, end, marker, from_bot=True):
    """Latest message between two dates (end exclusive) containing `marker`."""
    found = find_messages(start, end, marker, from_bot)
    return found[0] if found else None


def reactors(message):
    detail = client.reactions_get(channel=channel, timestamp=message["ts"], full=True)
    people = {}
    for r in detail["message"].get("reactions", []):
        people.setdefault(r["name"], set()).update(u for u in r["users"] if u != me["user_id"])
    return people


def retire():
    """Tell the GitHub workflow to switch itself off for good."""
    if TEST_DATE:
        print("TEST MODE: would switch the workflow off now (skipped).")
        return
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write("retire=true\n")


def post_poll():
    post(
        f":christmas_tree: *Advent Calendar Draw {year}?* :christmas_tree:\n"
        f"Every day from 1 to 24 Dec at 9:45am, one lucky person working onsite "
        f"(:{EMOJI}: in the morning check-in) gets the day's Advent calendar present. "
        f"Weekend presents go to someone who was onsite that week and hasn't won yet.\n"
        f"*{POLL_MARKER}*\n"
        f":{YES}: Yes! Summon the bot!\n"
        f":{NO}: No game this year, ask us again next year.\n"
        f":{NEVER}: Never ask again. Bye bye Santa!\n"
        f"Votes close at 9:45am on Monday {RESULT_DAY.day} {RESULT_DAY:%b}."
    )


def announce_result():
    poll = find_message(POLL_DAY, RESULT_DAY, POLL_MARKER)
    if poll is None:
        print("No poll found this year, game is off.")
        return
    votes = reactors(poll)
    yes, no, never = (len(votes.get(k, ())) for k in (YES, NO, NEVER))
    tally = f"{yes} yes, {no} not this year, {never} never"
    if yes > no and yes > never:
        post(f":tada: The votes are in ({tally}): the {ON_MARKER} for {year}! "
             f"Every day from 1 to 24 Dec at 9:45am :gift:")
    elif never > yes and never > no:
        post(f"The votes are in ({tally}): the Advent Calendar Draw is retired and "
             f"won't ask again. Bye bye Santa! :wave:")
        retire()
    else:
        post(f"The votes are in ({tally}): no Advent Calendar Draw this year. "
             f"I'll ask again next November! :snowflake:")


def game_is_on():
    if year in SKIP_VOTE_YEARS:
        return True
    return find_message(RESULT_DAY, RESULT_DAY + DAY, ON_MARKER) is not None


def people_count(group):
    return f"{len(group)} person" if len(group) == 1 else f"{len(group)} people"


def eligible(r):
    """Who's in the draw for one check-in: everyone at :peter_mac: or an outside event.
    Returns (pool, emojis of events that had people)."""
    pool = set(r.get(EMOJI, set()))
    for e in EVENT_EMOJIS:
        pool |= r.get(e, set())
    return pool, [e for e in EVENT_EMOJIS if r.get(e)]


def weekend_draw():
    """Sat/Sun: draw from everyone who was in a weekday draw pool Mon-Fri this week
    (:peter_mac: or outside events) and hasn't won
    since Monday (including Saturday's winner on Sunday). If they've all won, draw from
    this week's :house: people who haven't won. If everyone has won, draw from everyone."""
    monday = today - today.weekday() * DAY
    checkins = find_messages(monday, monday + 5 * DAY, CHECKIN_TEXT, from_bot=False)
    onsite, home, events = set(), set(), []
    for c in checkins:
        r = reactors(c)
        pool_today, added = eligible(r)
        onsite |= pool_today
        events += [e for e in added if e not in events]
        home |= r.get(HOME_EMOJI, set())
    winners = set()
    for m in find_messages(monday, today, "Advent Calendar Day"):  # this week's draw posts
        winners |= set(re.findall(r"<@(\w+)>", m.get("text", "")))
    everyone = onsite | home
    onsite -= winners
    home -= winners | onsite
    where = " ".join(f":{e}:" for e in [EMOJI] + events)
    day = f"Advent Calendar Day {today.day} ({today:%A})"
    if onsite:
        pool, note = onsite, f"second-chance draw: {people_count(onsite)} at {where} this week without a win yet"
    elif home:
        pool, note = home, (f"everyone at {where} this week has won, so this draw is from "
                            f"{people_count(home)} at :{HOME_EMOJI}: this week without a win yet")
    elif everyone:
        pool, note = everyone, (f"everyone who checked in this week has already won, so this "
                                f"draw is from all {people_count(everyone)} again")
    else:
        post(f":christmas_tree: {day}: no one checked in this week, "
             f"so today's present stays wrapped :gift:")
        return
    winner = random.choice(sorted(pool))
    post(f":christmas_tree: *{day}* :christmas_tree:\n"
         f":gift: Today's present goes to <@{winner}>! ({note})")


def draw():
    if today.weekday() >= 5:
        weekend_draw()
        return
    checkin = find_message(today, today + DAY, CHECKIN_TEXT, from_bot=False)
    if checkin is None:
        print("No check-in message found today.")
        return
    r = reactors(checkin)
    people, events = eligible(r)
    where = " ".join(f":{e}:" for e in [EMOJI] + events)
    note = f"drawn from {people_count(people)} at {where}"
    if not people:  # no one at Peter Mac or an event: draw from people working from home
        people = set(r.get(HOME_EMOJI, set()))
        note = (f"no one at :{EMOJI}: or an event today, so drawn from "
                f"{people_count(people)} at :{HOME_EMOJI}:")
    if not people:
        text = (f":christmas_tree: Advent Calendar Day {today.day}: no one has checked in "
                f"yet today, so today's present stays wrapped :gift:")
    else:
        winner = random.choice(sorted(people))
        text = (f":christmas_tree: *Advent Calendar Day {today.day}* :christmas_tree:\n"
                f":gift: Today's present goes to <@{winner}>! ({note})")
    post(text, thread_ts=checkin["ts"], reply_broadcast=True)


mode = os.environ.get("MODE") or "auto"
if mode == "draw":
    draw()
    sys.exit(0)
if mode == "poll":
    post_poll()
    sys.exit(0)

# Automatic run: only act if it started between 9:30 and 9:59 Melbourne time.
if not WINDOW_START <= now.time() < WINDOW_END:
    print(f"Not between 9:30 and 9:59 in Melbourne ({now:%a %d %b %H:%M}), skipping.")
    sys.exit(0)

if today == POLL_DAY and year not in SKIP_VOTE_YEARS:
    post_poll()
elif today == RESULT_DAY and year not in SKIP_VOTE_YEARS:
    announce_result()
elif D(year, 12, 1) <= today <= D(year, 12, 24):
    if game_is_on():
        draw()   # weekdays: today's check-in; weekends: this week's check-ins minus winners
    else:
        print(f"No draw today ({today:%a %d %b}): game is off.")
elif today == D(year, 12, 25):
    if game_is_on():
        post(":christmas_tree: Merry Christmas everyone! :santa: :gift:")
else:
    print(f"Nothing scheduled for {today:%a %d %b}. "
          f"This year's poll: {POLL_DAY:%a %d %b}, result: {RESULT_DAY:%a %d %b}.")
