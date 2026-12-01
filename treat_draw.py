"""
Daily Peter Mac treat draw.

Finds today's Slackbot "Where are you working from today?" message in #general,
collects everyone who reacted with :peter_mac:, picks one at random and announces it.

Env vars:
  SLACK_BOT_TOKEN   xoxb-... token of your Slack app
  SLACK_CHANNEL_ID  ID of #general (e.g. C01234567)
"""
import datetime
import os
import random
import sys
import zoneinfo

from slack_sdk import WebClient

TZ = zoneinfo.ZoneInfo("Australia/Melbourne")
EMOJI = "peter_mac"
PROMPT_TEXT = "Where are you working from today?"
WINDOW_START = datetime.time(9, 30)
WINDOW_END = datetime.time(10, 0)               # draws only if the run starts 9:30-9:59

client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
channel = os.environ["SLACK_CHANNEL_ID"]
now = datetime.datetime.now(TZ)

START = datetime.date(2026, 12, 1)
END = datetime.date(2026, 12, 24)
CHRISTMAS = datetime.date(2026, 12, 25)

if os.environ.get("FORCE") != "1":
    if not WINDOW_START <= now.time() < WINDOW_END:
        print(f"Not between 9:30 and 9:59 in Melbourne ({now:%a %d %b %H:%M}), skipping.")
        sys.exit(0)
    if now.date() == CHRISTMAS:
        client.chat_postMessage(channel=channel, text=":christmas_tree: Merry Christmas everyone! :santa: :gift:")
        print("Posted Christmas message.")
        sys.exit(0)
    if not (START <= now.date() <= END) or now.weekday() >= 5:
        print(f"Outside the draw period or a weekend ({now:%a %d %b}), skipping.")
        sys.exit(0)

# 1. Find today's Slackbot reminder message
midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
history = client.conversations_history(channel=channel, oldest=str(midnight.timestamp()), limit=200)
msg = next((m for m in history["messages"] if PROMPT_TEXT in m.get("text", "")), None)
if msg is None:
    print("No reminder message found today.")
    sys.exit(0)

# 2. Collect everyone who reacted :peter_mac:
detail = client.reactions_get(channel=channel, timestamp=msg["ts"], full=True)
people = set()
for r in detail["message"].get("reactions", []):
    if r["name"] == EMOJI:
        people.update(r["users"])

# 3. Draw and announce (as a reply in the reminder's thread, also shown in channel)
if not people:
    text = (f":christmas_tree: Advent Calendar Day {now.day}: no one has checked in at "
            f"Peter Mac yet today, so today's present stays wrapped :gift:")
else:
    winner = random.choice(sorted(people))
    text = (f":christmas_tree: *Advent Calendar Day {now.day}* :christmas_tree:\n"
            f":gift: Today's present goes to <@{winner}>! "
            f"(drawn from {len(people)} people at :{EMOJI}:)")

client.chat_postMessage(channel=channel, thread_ts=msg["ts"], reply_broadcast=True, text=text)
print(text)
