"""The app's pages: Home, Lobby, Heroes, Search, Player (also used for My Stats) and account setup.

Each page builds its widgets into self.frame. Slow data is loaded with app.run_task(work, on_done):
work runs on a worker thread, on_done runs on the main thread, and only if the user is still on
the same page (otherwise the result is dropped).
"""

import logging
import os
import time
import tkinter as tk
from tkinter import ttk
import webbrowser
from collections import Counter
from typing import Any, Dict

import customtkinter as ctk
import pytesseract

import assets
import deadlock_api
import diagnostics
import game_window
import paths
from patches import lines_about, news
from coach import ALONE_UNITS, COACH_MATCHES, LEVEL_WORDS, PHASES, QUICK_DEATH_S, coach_report, load_map, load_matches
from match_review import REVIEW_STATS, MatchUnavailable, match_review, rate_match, story
from performance import compared_text
from guides import hero_guide
from item_trends import item_trends
from matchups import hero_breakdown, matchup_details
from player_lookup import search_player
from postgame import last_session, load_end_screens, recent_matches
from profiles import (API_GAME_MODES, LOW_SAMPLE_GAMES, MATCH_TYPES, RANK_BANDS, filter_matches, hero_rank_curve, hero_tier_list, hero_trends,
                      PROGRESS_GAMES, party_games, player_profile, teammates, when)
import history
from report import TEAM_TITLES, history_text, progress_texts, team_summary, threats
from scoreboard_ocr import find_tesseract
from screenshot_manager import get_screenshot_path
from settings import get_me, get_preferences, guessed_me, load_settings, save_settings, set_me, set_preference
from ui import images, theme
from ui.theme import (BADGE_COLORS, COLORS, FONT, HEADING_FONT, ITEM_SLOT_COLORS, MATCHUP_COLORS, PARTY_COLORS, button, card, dropdown,
                      is_light, label, pill, segmented, switch)
from version import DOWNLOAD_URL, __version__
from ui.charts import (ITEM_DAYS, ITEM_TREND_SPAN, ChartTable, Column, advantage_bar, change_text, change_tip, death_map, form_chart, hero_cell, item_cell,
                       percentile_bar, score_color, trend_cell, trend_chart, trend_color, trend_tip, verdict)
from ui.widgets import item_tile, item_tooltip_text, tooltip
from utils.logger import LOG_DIR
from ui.widgets import badge_pill, bind_click, data_table, hero_label, matchup_strip, player_card, player_tile, rank_pill

MODES = list(API_GAME_MODES)  # ["Normal", "Street Brawl"]
HOTKEY_TEXT = "Ctrl+Shift+D"
logger = logging.getLogger(__name__)
BANDS = dict(RANK_BANDS)      # label -> (lowest tier, highest tier) or None


def pct(value) -> str:
    return f"{value:.0%}" if value is not None else ""


def clock(unix_time: float) -> str:
    return time.strftime("%I:%M %p", time.localtime(unix_time)).lstrip("0")


def section(parent, title: str) -> tuple:
    """A card with a small upper-case title. Returns (outer, inner)."""
    outer, inner = card(parent, padding=16)
    label(inner, title.upper(), size=9, color="dim", bold=True, bg="card").pack(anchor="w", pady=(0, 8))
    return outer, inner


def account_finder(parent, app):
    """A Steam-name box with a Find button, for setting your account where the page says to."""
    row = tk.Frame(parent, bg=COLORS["card"])
    entry = ctk.CTkEntry(row, width=200, height=32, corner_radius=8, border_width=1, font=(FONT, 11),
                         placeholder_text="Your Steam name", fg_color=COLORS["button"], border_color=COLORS["card_border"],
                         text_color=COLORS["text"], placeholder_text_color=COLORS["faint"])
    entry.pack(side="left")
    entry.bind("<Return>", lambda event: app.search(entry.get()))
    button(row, "Find me", lambda: app.search(entry.get()), primary=True).pack(side="left", padx=(8, 0))
    return row


class Page:
    nav = None  # which top-bar tab to highlight

    def __init__(self, app, parent, **options):
        self.app = app
        self.options = options
        self.frame = tk.Frame(parent, bg=COLORS["bg"])
        self.build(**options)

    def reload(self):
        self.app.navigate(type(self), push=False, **self.options)

    def unavailable(self, parent, what: str, bg: str = "card"):
        """In place of a part of the page that didn't load: says so, with a button to try again."""
        label(parent, f"Couldn't load {what}: the stats server is slow or busy right now.",
              color="dim", bg=bg, justify="left", wraplength=280).pack(anchor="w", pady=(4, 10))
        button(parent, "Try again", self.reload).pack(anchor="w")

    def build(self, **options):
        raise NotImplementedError

    def message(self, text: str, parent=None, bg: str = "bg"):
        label(parent or self.frame, text, size=12, color="dim", bg=bg, justify="center").pack(expand=True, pady=40)

    def heading(self, title: str, subtitle: str = "", size: int = 20, gap: int = 12) -> tk.Frame:
        row = tk.Frame(self.frame, bg=COLORS["bg"])
        row.pack(fill="x", pady=(0, gap))
        label(row, title, size=size, heading=True).pack(side="left")
        if subtitle:
            label(row, subtitle, color="dim").pack(side="left", padx=14, pady=(size // 3, 0))
        return row

    def clear(self, widget):
        for child in widget.winfo_children():
            child.destroy()


class HomePage(Page):
    nav = "home"

    def build(self):
        title = tk.Frame(self.frame, bg=COLORS["bg"])
        title.pack(anchor="w")
        label(title, "Deadlock Analyzer", size=26, heading=True).pack(side="left")
        label(title, f"v{__version__}", size=11, color="dim").pack(side="left", padx=(10, 0), pady=(10, 0))
        watching = ("Auto-detect is on: open the Esc menu on the PLAYERS tab in game and your lobby appears here."
                    if self.app.watching else "Auto-detect is off: press Ctrl+Shift+D in game to capture the lobby.")
        label(self.frame, watching, size=11, color="dim").pack(anchor="w", pady=(0, 18))
        if not find_tesseract():
            outer, inner = card(self.frame, padding=14)
            outer.pack(fill="x", pady=(0, 16))
            label(inner, "One more thing to install: the OCR engine", size=14, heading=True, bg="card").pack(anchor="w")
            label(inner, "The app reads the scoreboard with Tesseract OCR, a free program that isn't installed yet. "
                         "Click below to install it with Windows' own installer (winget); allow it if Windows asks.",
                  color="dim", bg="card", justify="left", wraplength=900).pack(anchor="w", pady=(4, 10))
            button(inner, "Install Tesseract", self.app.install_tesseract, primary=True).pack(anchor="w")
        if self.app.update_tag:
            outer, inner = card(self.frame, padding=14)
            outer.pack(fill="x", pady=(0, 16))
            label(inner, f"Version {self.app.update_tag.lstrip('v')} is out (you have {__version__})", size=14, heading=True,
                  bg="card").pack(anchor="w")
            one_click = paths.INSTALLED and (self.app.update_release or {}).get("sha256")
            label(inner, "Update now downloads it, checks it's the genuine file and installs it: the app closes and opens "
                         "again, with your settings and notes kept." if one_click else
                         "Download it and run it: it updates this app and keeps your settings and notes.",
                  color="dim", bg="card").pack(anchor="w", pady=(4, 10))
            buttons = tk.Frame(inner, bg=COLORS["card"])
            buttons.pack(anchor="w")
            if one_click:
                button(buttons, "Update now", self.app.update_now, primary=True).pack(side="left", padx=(0, 8))
            button(buttons, "Download update", lambda: webbrowser.open(DOWNLOAD_URL), primary=not one_click).pack(side="left")

        grid = tk.Frame(self.frame, bg=COLORS["bg"])
        grid.pack(fill="x")
        for column in range(3):
            grid.columnconfigure(column, weight=1, uniform="home")
        self.account_section(grid)[0].grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.lobby_section(grid)[0].grid(row=0, column=1, sticky="nsew", padx=8)
        self.explore_section(grid)[0].grid(row=0, column=2, sticky="nsew", padx=(8, 0))

        lower = tk.Frame(self.frame, bg=COLORS["bg"])
        lower.pack(fill="both", expand=True, pady=(16, 0))
        lower.columnconfigure(0, weight=1, uniform="lower")
        lower.columnconfigure(1, weight=1, uniform="lower")
        heroes_outer, self.heroes_box = section(lower, "Strongest heroes right now · Normal")
        heroes_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        recent_outer, self.recent_box = section(lower, "Your recent matches")
        recent_outer.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.load_lower()

    def account_section(self, parent):
        outer, inner = section(parent, "Your account")
        me = get_me()
        guesses = [] if me else guessed_me(load_settings().get("me_guess"))
        if guesses:
            self.ask_is_this_you(inner, guesses)
            return outer, inner
        if not me:
            label(inner, "Start here: find your Steam account, so the app\nknows you in every lobby and shows your matchup.",
                  color="dim", bg="card", justify="left").pack(anchor="w")
            account_finder(inner, self.app).pack(anchor="w", pady=(12, 0))
            return outer, inner
        label(inner, me["name"], size=16, heading=True, bg="card").pack(anchor="w")
        row = tk.Frame(inner, bg=COLORS["card"])
        row.pack(anchor="w", pady=(12, 0))
        button(row, "My stats", self.app.open_my_stats, primary=True).pack(side="left")
        button(row, "Change account", self.app.focus_search).pack(side="left", padx=8)
        return outer, inner

    def ask_is_this_you(self, inner, guesses):
        """Before the account is set: the player(s) found in every lobby captured so far. The avatar tells
        accounts with the same name apart; clicking the name opens their page to check."""
        label(inner, "Is this you?" if len(guesses) == 1 else "Is one of these you?", size=14, heading=True,
              bg="card").pack(anchor="w")
        # No search box of its own (the top bar has one): with an update notice too, it pushed Home past the window
        hint = label(inner, "In every lobby so far. Not you? Search your name", size=9, color="dim", bg="card")
        hint.pack(anchor="w")
        bind_click(hint, self.app.focus_search)
        missing = [g["avatar_url"] for g in guesses if g["avatar_url"] and g["avatar_url"] not in self.app.avatars.data]
        if missing:  # after a restart: fetch them, then draw the page again (once: a failed fetch returns nothing)
            self.app.run_task(lambda: self.app.avatars.download(missing),
                              lambda got: (self.app.avatars.store(got), self.reload()) if got else None)
        for g in guesses:
            row = tk.Frame(inner, bg=COLORS["card"])
            row.pack(fill="x", pady=(6, 0))
            who = tk.Frame(row, bg=COLORS["card"])
            who.pack(side="left")
            tk.Label(who, image=self.app.avatars.get(g["avatar_url"], 28), bg=COLORS["card"]).pack(side="left")
            name = g["name"] if len(g["name"]) <= 18 else g["name"][:17] + "…"
            label(who, f" {name}", size=11, bold=True, bg="card").pack(side="left")
            bind_click(who, lambda g=g: self.app.open_player(g["account_id"]))
            tooltip(who, "Open their page to check it's you")
            button(row, "That's me", lambda g=g: self.confirm_me(g), primary=True).pack(side="right")

    def confirm_me(self, g):
        set_me(g["name"], g["account_id"])
        logger.info("Account set from the Is this you? question")
        self.app.set_status(f"Saved: you are {g['name']}. You'll be identified exactly in every lobby.")
        self.reload()

    def lobby_section(self, parent):
        outer, inner = section(parent, "Last lobby")
        lobby = self.app.lobby
        if not lobby:
            label(inner, "In a match, press Esc and open the PLAYERS tab.\nYour lobby appears here a few seconds later.\n"
                         "Keep Deadlock in English: the app reads its text.", color="dim", bg="card", justify="left").pack(anchor="w")
            if get_screenshot_path():  # only once there's something to analyse
                button(inner, "Analyze latest screenshot", self.app.analyze_latest).pack(anchor="w", pady=(12, 0))
            return outer, inner
        label(inner, f"{len(lobby['results'])} players · {clock(lobby['time'])}", size=16, heading=True, bg="card").pack(anchor="w")
        for team, title in TEAM_TITLES.items():
            members = [r for r in lobby["results"] if r["team"] == team]
            parties = [p for p in lobby["parties"] if lobby["results"][p[0]]["team"] == team]
            label(inner, f"{title.title()}: {team_summary(members, parties)}", size=9, color="dim", bg="card",
                  justify="left", wraplength=320).pack(anchor="w")
        button(inner, "Open lobby", self.app.open_lobby, primary=True).pack(anchor="w", pady=(12, 0))
        return outer, inner

    def explore_section(self, parent):
        outer, inner = section(parent, "Explore")
        label(inner, "Hero win rates and pick rates, or look up\nany player by their Steam name.",
              color="dim", bg="card", justify="left").pack(anchor="w")
        row = tk.Frame(inner, bg=COLORS["card"])
        row.pack(anchor="w", pady=(12, 0))
        button(row, "Hero tier list", self.app.open_heroes, primary=True).pack(side="left")
        button(row, "Search a player", self.app.focus_search).pack(side="left", padx=8)
        return outer, inner

    def load_lower(self):
        """Fill the two lower sections in the background (the tier list is cached for the session)."""
        me = get_me()
        for box in (self.heroes_box, self.recent_box):
            label(box, "Loading...", color="dim", bg="card").pack(anchor="w")

        def work():
            names = self.app.hero_names_by_id()
            tiers = self.app.cache.get(("tiers", "Normal", "All ranks")) or hero_tier_list(names, "normal")
            recent = recent_matches(player_profile(me["account_id"], names)["recent"], load_end_screens()) if me else None
            return tiers, recent

        def done(result):
            tiers, recent = result
            session = last_session(recent) if recent else None
            recent = recent[:8] if recent else recent
            self.app.cache[("tiers", "Normal", "All ranks")] = tiers
            for box in (self.heroes_box, self.recent_box):
                for widget in box.winfo_children()[1:]:  # keep each section's title
                    widget.destroy()
            for n, r in enumerate(tiers[:8], start=1):
                row = tk.Frame(self.heroes_box, bg=COLORS["card"])
                row.pack(fill="x", pady=2)
                label(row, f"{n}", color="faint", bg="card", width=2, anchor="w").pack(side="left")
                hero_label(row, r["hero"], "card", size=24, color=COLORS["text"]).pack(side="left")
                label(row, f"{r['pick_rate']:.0%} picked", bg="card", color="dim").pack(side="right")
                label(row, f"{r['win_rate']:.1%}", bg="card", color="win", bold=True).pack(side="right", padx=14)
                bind_click(row, lambda hero=r["hero"]: self.app.open_hero(hero))
            button(self.heroes_box, "Full tier list", self.app.open_heroes).pack(anchor="w", pady=(10, 0))
            if recent is None:
                label(self.recent_box, "Set your account to see your recent matches here.", color="dim", bg="card").pack(anchor="w")
                return
            if session:
                s = session
                souls = f" · {s['souls_per_min']:,.0f} souls/min" if s["souls_per_min"] else ""
                rank = (f" · rank\u00a0{s['rank_change']:+,}\u00a0over\u00a0{s['ranked_games']}\u00a0ranked"  # wraps as one piece
                        if s["rank_change"] is not None else "")
                label(self.recent_box, f"Last session, {when(s['ended'])}: {s['games']} game{'s' if s['games'] > 1 else ''} · "
                      f"{s['wins']}-{s['losses']} · {s['kills']:.1f}/{s['deaths']:.1f}/{s['assists']:.1f}{souls}{rank}",
                      bg="card", bold=True, justify="left", wraplength=500).pack(anchor="w", pady=(0, 6))
            for m in recent:
                row = tk.Frame(self.recent_box, bg=COLORS["card"])
                row.pack(fill="x", pady=2)
                won = {True: ("WIN", COLORS["win"]), False: ("LOSS", COLORS["loss"])}.get(m["won"], ("?", COLORS["button"]))
                result = pill(row, *won)
                result.configure(width=46)  # same width for WIN and LOSS, so the columns line up
                result.pack(side="left", padx=(0, 10))
                hero_label(row, m["hero"], "card", size=24, color=COLORS["text"]).pack(side="left")
                label(row, f"{m['mode']} · {when(m['start_time'])}", bg="card", color="dim").pack(side="right")
                label(row, f"{m['kills']}/{m['deaths']}/{m['assists']}", bg="card").pack(side="right", padx=14)
                bind_click(row, lambda match_id=m["match_id"]: self.app.open_match(match_id))
            button(self.recent_box, "All my stats", self.app.open_my_stats).pack(anchor="w", pady=(10, 0))
        self.app.run_task(work, done)


class LobbyPage(Page):
    nav = "lobby"

    def build(self):
        lobby = self.app.lobby
        subtitle = f"captured {clock(lobby['time'])} · {os.path.basename(lobby['path'])}" if lobby else ""
        if lobby and lobby.get("match_id"):
            subtitle += f" · match {lobby['match_id']}"
        row = self.heading("Lobby", subtitle, size=16, gap=6)
        button(row, "Open screenshot...", self.app.open_screenshot).pack(side="right")
        button(row, "Analyze latest", self.app.analyze_latest).pack(side="right", padx=8)
        if lobby and lobby.get("match_id"):
            review = button(row, "Review this match", lambda: self.app.open_match(lobby["match_id"]), primary=True)
            review.pack(side="right")
            tooltip(review, "The full match: scoreboards, your build and how you played on your hero.\n"
                            "Available once the match is over.")
        if not lobby:
            self.message("No lobby yet.\n\nOpen the Esc menu on the PLAYERS tab in game, or analyze a saved screenshot.")
            return
        if not lobby["results"]:
            self.message("No players found in that screenshot.\n\nMake sure the Esc menu is open on the PLAYERS tab.")
            return

        show = get_preferences()
        if lobby.get("matchup") and show["show_matchup"]:
            matchup_strip(self.frame, lobby["matchup"], on_open=lambda: self.app.navigate(MatchupPage)).pack(
                side="bottom", fill="x", pady=(6, 0))
        results, parties = lobby["results"], lobby["parties"]
        notes = history.load_notes()  # read again on every visit: a note written on a player page shows on Back
        for r in results:
            if r["status"] == "found" and not r.get("is_me"):
                r["my_note"] = notes.get(str(r["account_id"]), {}).get("text", "")
        party_of = {i: (PARTY_COLORS[n % len(PARTY_COLORS)], f"PARTY {chr(65 + n)}")
                    for n, party in enumerate(parties) for i in party}
        watch = dict(threats(results, parties))  # shown as a WATCH pill on those cards: no extra space
        for i, r in enumerate(results):
            r["watch"] = watch.get(i)
        summaries = {}  # team -> (its summary label, its results, its parties)
        per_row = max(sum(r["team"] == team for r in results) for team in TEAM_TITLES)
        # ponytail: tiles are sized for the window at build time; resizing re-wraps on the next visit
        tile_width = (self.app.root.winfo_width() - 40) // per_row - 8 - 20  # gaps, then the tile's padding
        for t, (team, title) in enumerate(TEAM_TITLES.items()):
            members = [i for i, r in enumerate(results) if r["team"] == team]
            team_parties = [p for p in parties if results[p[0]]["team"] == team]
            head = tk.Frame(self.frame, bg=COLORS["bg"])
            head.pack(fill="x", pady=(10 if t else 0, 4))
            tk.Frame(head, bg=COLORS[team], width=4, height=20).pack(side="left", padx=(0, 10))
            label(head, title, size=13, color=team, heading=True).pack(side="left")
            summary = label(head, team_summary([results[i] for i in members], team_parties), size=10, color="dim",
                            justify="left", wraplength=900)
            summaries[team] = (summary, [results[i] for i in members], team_parties)
            summary.pack(side="left", padx=12)
            row = tk.Frame(self.frame, bg=COLORS["bg"])
            row.pack(fill="x")
            row.columnconfigure(tuple(range(per_row)), weight=1, uniform="tiles")
            for n, i in enumerate(members):
                r = results[i]
                player_tile(row, r, COLORS[team], self.app.avatars, tile_width, party=party_of.get(i), show=show,
                            on_open=lambda r=r: self.app.open_player(r["account_id"]), on_search=self.app.search
                            ).grid(row=0, column=n, sticky="nsew", padx=(0 if n == 0 else 4, 0 if n == per_row - 1 else 4))
        if parties:  # how much each party has played together: loaded after the lobby is on screen
            def load():
                found = deadlock_api.parallel(*[lambda p=p: party_games([results[i]["account_id"] for i in p]) for p in parties],
                                                allow_failures=True)
                return {tuple(p): games for p, games in zip(parties, found) if games}

            def done(games):
                for summary, members, team_parties in summaries.values():
                    summary.config(text=team_summary(members, team_parties, games))
            self.app.run_task(load, done)


def counter_item_tip(item: Dict[str, Any], against: str) -> str:
    lines = [item["name"], f"{item['win_rate']:.0%} win rate against {against}, {item['usual_win_rate']:.0%} usually",
             f"About {item['lift'] * 100:+.1f} points beyond what the matchup itself does"]
    if item.get("bought_share"):
        lines.append(f"Bought in {item['bought_share']:.0%} of these games")
    return "\n".join(lines)


class MatchupPage(Page):
    """Your hero against this lobby: the overall read, each enemy (hero and player), and what to buy."""
    nav = "lobby"

    def build(self):
        lobby = self.app.lobby
        matchup = lobby.get("matchup") if lobby else None
        if not matchup:
            self.heading("Your matchup")
            self.message("Your matchup appears here once you're in a lobby and the app knows your account\n"
                         "(search your Steam name, open your page, and click \"Set as my account\").")
            return
        results = lobby["results"]
        me = next(r for r in results if r.get("is_me"))
        ids = {name: hero_id for hero_id, name in self.app.hero_names_by_id().items()}
        enemies = [r for r in results if r["team"] != me["team"] and r["hero"] in ids]
        allies = [r for r in results if r["team"] == me["team"] and not r.get("is_me") and r["hero"] in ids]
        key = ("matchup", lobby["time"])
        if key in self.app.cache:
            self.show(self.app.cache[key], matchup, me, enemies, allies, ids)
            return
        self.message(f"Loading your {me['hero']} matchup...")

        def work():
            details = matchup_details(ids[me["hero"]], [ids[r["hero"]] for r in enemies],
                                      [ids[r["hero"]] for r in allies], matchup.get("game_mode", "normal"))
            shown = details["team_items"] + [i for e in details["enemies"] for i in e.get("counter_items", [])]
            deadlock_api.parallel(lambda: assets.load_many((i["image"] for i in shown), assets.ITEM_MAX_SIDE),
                                  lambda: assets.load(images.hero_card_url(me["hero"]), assets.PORTRAIT_MAX_SIDE))
            return details

        def done(details):
            self.app.cache[key] = details
            self.show(details, matchup, me, enemies, allies, ids)

        def failed(error):
            self.clear(self.frame)
            self.heading("Your matchup")
            self.unavailable(self.frame, "your matchup", bg="bg")
        self.app.run_task(work, done, failed)

    def show(self, d, matchup, me, enemy_results, ally_results, ids):
        self.clear(self.frame)
        hero = me["hero"]
        names = {hero_id: name for name, hero_id in ids.items()}
        players = {ids[r["hero"]]: r for r in enemy_results + ally_results}  # each hero is in a match once
        mode = "Street Brawl" if d["game_mode"] == "street_brawl" else "normal"
        shift = d["expected"] - d["average_win_rate"]
        word, kind = verdict(shift)

        # The overall read
        outer, top = card(self.frame, padding=14)
        outer.pack(fill="x")
        portrait = images.hero_card(hero, 96)
        if portrait:
            tk.Label(top, image=portrait, bg=COLORS["card"]).pack(side="left", padx=(0, 16))
        summary = tk.Frame(top, bg=COLORS["card"])
        summary.pack(side="left", fill="y")
        label(summary, "YOUR MATCHUP", size=10, color="dim", bold=True, bg="card").pack(anchor="w")
        label(summary, f"{hero} vs this team", size=20, heading=True, bg="card",
              color=images.readable(images.hero_color(hero))).pack(anchor="w")
        line = tk.Frame(summary, bg=COLORS["card"])
        line.pack(anchor="w", pady=(4, 4))
        label(line, f"≈ {d['expected']:.1%}", size=18, bold=True, bg="card",
              color={"good": "win", "bad": "loss", "even": "text"}[kind]).pack(side="left")
        pill(line, f"{word} {shift * 100:+.1f}", MATCHUP_COLORS[kind], size=10).pack(side="left", padx=10)
        label(summary, f"Your {hero} wins {d['average_win_rate']:.1%} of {mode} games; against these heroes, about "
                       f"{shift * 100:+.1f} points. A rough read: the players matter more than the heroes.",
              size=10, color="dim", bg="card", justify="left", wraplength=470).pack(anchor="w")
        if d["allies"]:
            team = tk.Frame(top, bg=COLORS["card"])
            team.pack(side="right", anchor="n")
            label(team, "WITH YOUR TEAM", size=10, color="dim", bold=True, bg="card").pack(anchor="e", pady=(0, 6))
            for a in d["allies"]:
                row = tk.Frame(team, bg=COLORS["card"])
                row.pack(anchor="e", pady=2)
                ally = names.get(a["hero_id"], "?")
                hero_label(row, ally, "card", size=22, color=COLORS["text"]).pack(side="left", padx=(0, 8))
                faded = a["games"] < LOW_SAMPLE_GAMES
                advantage_bar(row, a["vs_average"], width=90, faded=faded).pack(side="left", padx=(0, 6))
                label(row, f"{a['vs_average'] * 100:+.1f}", size=10, bold=True, bg="card",
                      color="faint" if faded else "win" if a["vs_average"] >= 0 else "loss", width=5, anchor="e").pack(side="left")
                tooltip(row, f"{hero} with {ally}: {a['win_rate']:.1%} win rate in {a['games']:,} games\n"
                             f"({a['vs_average'] * 100:+.1f} vs your {hero}'s average)" + ("\nFew games: take it lightly" if faded else ""))

        # Each enemy, toughest first
        label(self.frame, "AGAINST EACH ENEMY  ·  toughest first  ·  bars: your win rate against their hero, "
                          "from your usual (the middle line)", size=10, color="dim", bold=True).pack(anchor="w", pady=(12, 4))
        grid = tk.Frame(self.frame, bg=COLORS["bg"])
        grid.pack(fill="x")
        per_row = 3 if len(d["enemies"]) > 4 else 2  # 6v6: two rows of three, so the whole page fits
        grid.columnconfigure(tuple(range(per_row)), weight=1, uniform="enemies")
        for n, e in enumerate(d["enemies"]):
            box_outer, box = card(grid, padding=10)
            column = n % per_row
            box_outer.grid(row=n // per_row, column=column, sticky="nsew", pady=4,
                           padx=(0 if column == 0 else 5, 0 if column == per_row - 1 else 5))
            self.enemy_card(box, e, players.get(e["hero_id"]), names.get(e["hero_id"], "?"), hero, d)

        # What to buy against the whole team
        if d["team_items"]:
            shelf_outer, shelf = card(self.frame, padding=12)
            shelf_outer.pack(fill="x", pady=(8, 0))
            label(shelf, "BUY AGAINST THIS TEAM", size=10, color="dim", bold=True, bg="card").pack(anchor="w")
            label(shelf, "items that win more than they usually do against these heroes (hover for details)",
                  size=10, color="faint", bg="card").pack(anchor="w", pady=(0, 8))
            row = tk.Frame(shelf, bg=COLORS["card"])
            row.pack(fill="x")
            for item in d["team_items"]:
                cell = tk.Frame(row, bg=COLORS["card"])
                cell.pack(side="left", padx=(0, 18))
                tk.Label(cell, image=images.item_icon(item, 34), bg=COLORS["card"]).pack(side="left", padx=(0, 8))
                text = tk.Frame(cell, bg=COLORS["card"])
                text.pack(side="left")
                label(text, item["name"], size=11, bg="card").pack(anchor="w")
                label(text, f"{item['lift'] * 100:+.1f} vs usual", size=10, bold=True, color="win", bg="card").pack(anchor="w")
                tooltip(cell, counter_item_tip(item, "this team"))
        self.app.set_status(f"{hero} vs this team · hover bars and items for the numbers")

    def enemy_card(self, box, e, player, enemy, hero, d):
        head = tk.Frame(box, bg=COLORS["card"])
        head.pack(fill="x")
        hero_label(head, enemy, "card", size=30, font_size=13).pack(side="left")
        if player:
            label(head, f"  {player['player']}", size=11, color="dim", bg="card").pack(side="left")
            rp = rank_pill(head, player.get("rank"))
            if rp:
                rp.pack(side="right")
        # The player on this hero: how dangerous are they?
        stats = (player or {}).get("hero_stats")
        if player and player["status"] == "found" and stats:
            danger = stats["games"] >= 20 and stats["win_rate"] >= 0.55
            label(box, f"{stats['games']} game{'' if stats['games'] == 1 else 's'} on {enemy} · {stats['win_rate']:.0%} WR · {stats['kda']:.1f} KDA",
                  size=10, color="loss" if danger else "text", bold=danger, bg="card").pack(anchor="w", pady=(4, 0))
        else:
            label(box, f"First recorded game on {enemy}" if player and player["status"] == "found" else "Player not identified",
                  size=10, color="dim", bg="card").pack(anchor="w", pady=(4, 0))
        badges = ([("WATCH", "watch")] if (player or {}).get("watch") else []) + (player or {}).get("badges", [])
        pills = tk.Frame(box, bg=COLORS["card"])
        pills.pack(fill="x", pady=(4, 6))
        for text, kind in badges[:3]:  # a fourth can overflow the card
            badge_pill(pills, player, text, kind, None, size=10).pack(side="left", padx=(0, 4))
        if not badges:
            tk.Frame(pills, bg=COLORS["card"], height=20).pack()  # keeps the cards in a row the same shape

        if e["win_rate"] is None:
            label(box, f"Too few {hero} vs {enemy} games to judge", size=10, color="faint", bg="card").pack(anchor="w")
            return
        rows = [("Matchup", e["win_rate"], e["vs_average"], e["games"])]
        if d["game_mode"] == "normal" and e["lane_win_rate"] is not None:
            rows.append(("In lane", e["lane_win_rate"], e["lane_vs_average"], e["lane_games"]))
        for title, win_rate, shift, games in rows:
            row = tk.Frame(box, bg=COLORS["card"])
            row.pack(fill="x", pady=1)
            label(row, title, size=10, color="dim", bg="card", width=7, anchor="w").pack(side="left")
            faded = games < LOW_SAMPLE_GAMES
            advantage_bar(row, shift, width=120, faded=faded).pack(side="left", padx=(0, 8))
            label(row, f"{win_rate:.1%}", size=10, bold=True, bg="card").pack(side="left")
            label(row, f"  {shift * 100:+.1f}", size=10, bold=True, bg="card",
                  color="faint" if faded else "win" if shift >= 0 else "loss").pack(side="left")
            where = "when laning against them" if title == "In lane" else "in all games together"
            tooltip(row, f"{hero} vs {enemy} {where}: {win_rate:.1%} in {games:,} games\n"
                         f"{shift * 100:+.1f} vs your {hero}'s average of {d['average_win_rate']:.1%}")
        if e["kda"] and d["usual_kda"]:
            kills, deaths, assists = e["kda"]
            usual = d["usual_kda"]
            label(box, f"Your K/D/A vs them {kills:.1f}/{deaths:.1f}/{assists:.1f}  ·  usually {usual[0]:.1f}/{usual[1]:.1f}/{usual[2]:.1f}",
                  size=10, color="dim", bg="card").pack(anchor="w", pady=(4, 0))
        if e["counter_items"]:
            row = tk.Frame(box, bg=COLORS["card"])
            row.pack(fill="x", pady=(6, 0))
            label(row, "Buy vs them", size=10, color="dim", bg="card").pack(side="left", padx=(0, 8))
            for item in e["counter_items"]:
                cell = tk.Frame(row, bg=COLORS["card"])
                cell.pack(side="left", padx=(0, 10))
                tk.Label(cell, image=images.item_icon(item, 24), bg=COLORS["card"]).pack(side="left", padx=(0, 4))
                label(cell, f"{item['lift'] * 100:+.1f}", size=10, bold=True, color="win", bg="card").pack(side="left")
                tooltip(cell, counter_item_tip(item, enemy))


class SearchPage(Page):
    nav = None

    def build(self, query: str):
        self.heading(f"Search: {query}")
        self.body = tk.Frame(self.frame, bg=COLORS["bg"])
        self.body.pack(fill="both", expand=True)
        self.message(f"Searching for {query}...", self.body)

        def work():
            results = search_player(query, self.app.hero_names_by_id(), progress=self.app.progress)
            return results, self.app.avatars.download(r.get("avatar_url") for r in results)
        self.app.run_task(work, lambda result: self.show(query, *result))

    def show(self, query, results, downloaded):
        self.app.avatars.store(downloaded)
        self.clear(self.body)
        if not results:
            self.message(f"No Steam profiles found for {query!r}.", self.body)
            return
        me = get_me()
        for r in results:
            r["is_me"] = bool(me and r["account_id"] == me["account_id"])
        exact = results[0]["note"] == "exact name"
        count = f"{len(results)} account" + ("" if len(results) == 1 else "s")
        hint = "" if me else "  Is one of them you? Open it and click \"Set as my account\"."
        label(self.body, (f"{count} with this exact name. Click one to see their stats." if exact
                          else "No exact match, so these are the closest names.") + hint, color="dim").pack(anchor="w", pady=(0, 8))
        columns = tk.Frame(self.body, bg=COLORS["bg"])
        columns.pack(fill="both", expand=True)
        frames = []
        for c in range(2):
            columns.columnconfigure(c, weight=1, uniform="search")
            frame = tk.Frame(columns, bg=COLORS["bg"])
            frame.grid(row=0, column=c, sticky="nsew", padx=(0, 8) if c == 0 else (8, 0))
            frames.append(frame)
        for n, r in enumerate(results):
            player_card(frames[n % 2], r, COLORS["accent"], self.app.avatars,
                        on_open=lambda r=r: self.app.open_player(r["account_id"]))
        self.app.set_status(f"{count} found")


def band_for(mode: str, band: str) -> str:
    """Street Brawl isn't ranked (the API refuses a rank filter for it), so it's always all ranks."""
    return band if mode == "Normal" else "All ranks"


def rank_dropdown(parent, mode: str, band: str, command):
    menu = dropdown(parent, list(BANDS), band, command)
    if mode != "Normal":
        menu.configure(state="disabled")
        tooltip(menu, "Street Brawl isn't ranked, so it can't be split by rank")
    return menu


def win_rate_color(row) -> str:
    """Green or red only when clearly above or below even, so the colour means something."""
    return COLORS["win"] if row["win_rate"] >= 0.515 else COLORS["loss"] if row["win_rate"] <= 0.485 else COLORS["text"]


class HeroesPage(Page):
    nav = "heroes"

    def build(self, mode: str = "Normal", band: str = "All ranks"):
        band = band_for(mode, band)
        self.mode, self.band = mode, band
        row = self.heading("Heroes", "win rate, pick rate and how they've moved · click a hero for matchups and items")
        segmented(row, MODES, mode, lambda m: self.app.open_heroes(m, band, push=False)).pack(side="right")
        rank_dropdown(row, mode, band, lambda b: self.app.open_heroes(mode, b, push=False)).pack(side="right", padx=10)
        self.body = tk.Frame(self.frame, bg=COLORS["bg"])
        self.body.pack(fill="both", expand=True)
        key, trends_key = ("tiers", mode, band), ("trends", mode, band)
        if key in self.app.cache and trends_key in self.app.cache:
            self.show(self.app.cache[key], self.app.cache[trends_key])
            return
        self.message("Loading hero stats...", self.body)

        def work():
            names = self.app.hero_names_by_id()
            rows, trends = deadlock_api.parallel(
                lambda: hero_tier_list(names, API_GAME_MODES[mode], BANDS[band]),
                lambda: hero_trends(names, API_GAME_MODES[mode], BANDS[band]), allow_failures=True)
            if rows is None:
                raise OSError("the stats server didn't answer")
            return rows, trends

        def done(result):
            rows, trends = result
            if trends:  # cached only when complete, so a missing trend is retried next visit
                self.app.cache[key], self.app.cache[trends_key] = rows, trends
            self.show(rows, trends)

        def failed(error):
            self.clear(self.body)
            self.unavailable(self.body, "hero stats", bg="bg")
            self.app.set_status(f"Hero stats didn't load ({error})")
        self.app.run_task(work, done, failed)

    def show(self, rows, trends=None):
        self.clear(self.body)
        weeks = len(trends["weeks"]) if trends else 0
        for n, r in enumerate(rows, start=1):
            r["position"] = n  # position by win rate, kept when re-sorting by another column
            r["trend"] = trends["heroes"].get(r["hero"]) if trends else None
        by_change = lambda r: (r["trend"] or {}).get("change")  # noqa: E731
        columns = [Column("position", "#", 40), Column("hero", "Hero", 150, draw=hero_cell(), align="w")]
        if trends:
            columns += [Column("trend", "Last 12 weeks", 130, draw=trend_cell(weeks), tip=trend_tip(weeks), sort=by_change),
                        Column("change", "Change", 80, text=lambda r: change_text(r["trend"]), sort=by_change,
                               color=lambda r: trend_color(r["trend"]), tip=lambda r, x, box: change_tip(r["trend"]))]
        columns += [
            Column("win_rate", "Win rate", 90, text=lambda r: f"{r['win_rate']:.1%}", color=win_rate_color),
            Column("pick_rate", "Pick rate", 90, text=lambda r: pct(r["pick_rate"])),
            Column("games", "Games", 100, text=lambda r: f"{r['games']:,}"),
            Column("kda", "KDA", 70, text=lambda r: f"{r['kda']:.2f}"),
            Column("ban_share", "Ban share", 90, text=lambda r: f"{r['ban_share']:.1%}" if r["ban_share"] is not None else "-"),
        ]
        ChartTable(self.body, columns, list(rows), height_rows=17,
                   on_click=lambda r: self.app.open_hero(r["hero"], self.mode, self.band)).pack(fill="both", expand=True)
        notes = ("Last 12 weeks: each hero's weekly win rate, every line on the same scale around its own average "
                 "(hover for each week). Change: the last 4 weeks against 9-12 weeks ago; steady = within chance, "
                 "or under half a point. " if trends else "Trends didn't load this time. ")
        label(self.body, notes + "Heroes with under 500 games are left out. Ban share = the hero's part of all "
                                 "recorded bans (ranked games only). Click a heading to sort.",
              size=9, color="dim", justify="left", wraplength=1080).pack(anchor="w", pady=(8, 0))
        self.app.set_status(f"{len(rows)} heroes")


def buy_time_text(seconds) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}" if seconds else "-"


class ItemsPage(Page):
    """Every shop item, like the heroes page: how often it's bought, win rate, and how it moved."""
    nav = "items"
    CATEGORIES = ["All", "Weapon", "Vitality", "Spirit"]

    def build(self, mode: str = "Normal", band: str = "All ranks", category: str = "All"):
        band = band_for(mode, band)
        self.mode, self.band, self.category = mode, band, category
        row = self.heading("Items", "how often they're bought, win rate, and how they've moved over two weeks")
        segmented(row, MODES, mode, lambda m: self.app.open_items(m, band, category, push=False)).pack(side="right")
        rank_dropdown(row, mode, band, lambda b: self.app.open_items(mode, b, category, push=False)).pack(side="right", padx=10)
        segmented(row, self.CATEGORIES, category, lambda c: self.app.open_items(mode, band, c, push=False)).pack(side="right")
        self.body = tk.Frame(self.frame, bg=COLORS["bg"])
        self.body.pack(fill="both", expand=True)
        key = ("items", mode, band)
        if key in self.app.cache:
            self.show(self.app.cache[key])
            return
        self.message("Loading item stats (the first time takes a few seconds)...", self.body)

        def work():
            data = item_trends(API_GAME_MODES[mode], BANDS[band])
            # All icons once (then they're on disk); gently, so the image server doesn't drop any
            assets.load_many((r["image"] for r in data["rows"]), assets.ITEM_MAX_SIDE, workers=4)
            return data

        def done(data):
            self.app.cache[key] = data
            self.show(data)

        def failed(error):
            self.clear(self.body)
            self.unavailable(self.body, "item stats", bg="bg")
        self.app.run_task(work, done, failed)

    def show(self, data):
        self.clear(self.body)
        rows = [r for r in data["rows"] if self.category == "All" or r.get("slot") == self.category.lower()]
        for n, r in enumerate(rows, start=1):
            r["position"] = n  # by how often it's bought, kept when re-sorting
        days = len(data["days"])
        by_change = lambda r: r["trend"].get("change")  # noqa: E731
        item_color = lambda r: images.readable(ITEM_SLOT_COLORS.get(r.get("slot"), COLORS["text"]))  # noqa: E731
        ChartTable(self.body, [
            Column("position", "#", 36),
            Column("name", "Item", 190, draw=item_cell(), align="w"),
            Column("trend", "Last 14 days", 130, draw=trend_cell(days, ITEM_TREND_SPAN),
                   tip=trend_tip(days, "name", ITEM_DAYS, ITEM_TREND_SPAN), sort=by_change),
            Column("change", "Change", 80, text=lambda r: change_text(r["trend"]), color=lambda r: trend_color(r["trend"]),
                   tip=lambda r, x, box: change_tip(r["trend"], ITEM_DAYS), sort=by_change),
            Column("bought", "Bought", 80, text=lambda r: f"{r['bought']:.1%}"),
            Column("win_rate", "Win rate", 80, text=lambda r: f"{r['win_rate']:.1%}", color=win_rate_color),
            Column("tier", "Tier", 50, text=lambda r: str(r.get("tier") or "-"), color=item_color),
            Column("cost", "Cost", 70, text=lambda r: f"{r['cost']:,}" if r.get("cost") else "-"),
            Column("buy_time", "Bought at", 80, text=lambda r: buy_time_text(r.get("buy_time"))),
        ], rows, height_rows=17).pack(fill="both", expand=True)
        label(self.body, "Bought = the share of players who bought it. Win rate when bought favours expensive late items "
                         "(only longer games get to buy them), so compare items of the same tier. Last 14 days: daily win rate, "
                         "every line on the same scale (hover for each day). Change: the last 7 days against the 7 before; "
                         "steady = within chance, or under half a point. Bought at = average game time of purchase.",
              size=9, color="dim", justify="left", wraplength=1080).pack(anchor="w", pady=(8, 0))
        self.app.set_status(f"{len(rows)} items")


class HeroPage(Page):
    nav = "heroes"

    def build(self, hero: str, mode: str = "Normal", band: str = "All ranks", view: str = "Stats"):
        band = band_for(mode, band)
        self.hero, self.mode, self.band, self.view = hero, mode, band, view
        self.message(f"Loading {hero}...")

        def work():
            names = self.app.hero_names_by_id()
            hero_id = next(i for i, n in names.items() if n == hero)
            cached_tiers = self.app.cache.get(("tiers", mode, band))
            cached_trends = self.app.cache.get(("trends", mode, band))
            tiers, breakdown, by_rank, trends, _ = deadlock_api.parallel(
                lambda: cached_tiers or hero_tier_list(names, API_GAME_MODES[mode], BANDS[band]),
                lambda: hero_breakdown(hero_id, names, API_GAME_MODES[mode], BANDS[band]),
                # Win rate at each rank: normal matches only (Street Brawl isn't ranked)
                lambda: hero_rank_curve(hero_id) if mode == "Normal" else [],
                lambda: cached_trends or hero_trends(names, API_GAME_MODES[mode], BANDS[band]),
                lambda: assets.load(images.hero_card_url(hero), assets.PORTRAIT_MAX_SIDE),
                allow_failures=True)
            breakdown = breakdown or {"toughest": None, "best": None, "items": None}
            breakdown["by_rank"] = by_rank
            try:
                guide = hero_guide(hero, breakdown["items"])
            except (OSError, ValueError) as e:
                logger.warning(f"No guide for {hero} ({e})")
                guide = None
            deadlock_api.parallel(
                lambda: assets.load_many((item.get("image") for item in breakdown["items"] or []), assets.ITEM_MAX_SIDE),
                lambda: assets.load_many(a["image"] for a in (guide or {}).get("abilities", [])))
            return tiers, breakdown, trends, guide
        self.app.run_task(work, lambda result: self.show(*result))

    def show(self, tiers, b, trends, guide):
        if tiers:
            self.app.cache[("tiers", self.mode, self.band)] = tiers
        if trends:
            self.app.cache[("trends", self.mode, self.band)] = trends
        self.clear(self.frame)
        stats = next((r for r in tiers or [] if r["hero"] == self.hero), None)

        outer, header = card(self.frame, padding=16)
        outer.pack(fill="x")
        portrait = images.hero_card(self.hero, 120)
        if portrait:
            tk.Label(header, image=portrait, bg=COLORS["card"]).pack(side="left", padx=(0, 18))
        info = tk.Frame(header, bg=COLORS["card"])
        info.pack(side="left", fill="y")
        label(info, self.hero, size=24, heading=True, bg="card", color=images.readable(images.hero_color(self.hero))).pack(anchor="w")
        label(info, f"{self.mode} · {self.band}", color="dim", bg="card").pack(anchor="w", pady=(0, 10))
        chips = tk.Frame(info, bg=COLORS["card"])
        chips.pack(anchor="w")
        if stats:
            for text in (f"#{tiers.index(stats) + 1} by win rate",  # tiers are sorted by win rate
                         f"{stats['win_rate']:.1%} win rate", f"{stats['pick_rate']:.0%} pick rate",
                         f"{stats['games']:,} games", f"{stats['kda']:.2f} KDA",
                         *([f"{stats['ban_share']:.1%} of bans"] if stats.get("ban_share") else [])):
                pill(chips, text, COLORS["button"], size=10, text_color=COLORS["text"]).pack(side="left", padx=(0, 6))
        controls = tk.Frame(header, bg=COLORS["card"])
        controls.pack(side="right", anchor="n")
        segmented(controls, MODES, self.mode, lambda m: self.app.open_hero(self.hero, m, self.band, push=False)).pack(anchor="e")
        rank_dropdown(controls, self.mode, self.band, lambda band: self.app.open_hero(self.hero, self.mode, band, push=False)).pack(anchor="e", pady=(8, 0))
        trend = trends["heroes"].get(self.hero) if trends else None
        if trend and len(trend["weeks"]) >= 2:
            chart = tk.Frame(header, bg=COLORS["card"])
            chart.pack(side="left", fill="both", expand=True, padx=(28, 20))
            label(chart, "WIN RATE · LAST 12 WEEKS", size=9, color="dim", bold=True, bg="card").pack(anchor="w")
            change = change_text(trend)
            change_label = label(chart, change + (" pts vs 2 months ago" if change[0] in "▲▼" else ""), size=9,
                                 bold=True, color=trend_color(trend), bg="card")
            change_label.pack(anchor="w")
            if change_tip(trend):
                tooltip(change_label, change_tip(trend))
            trend_chart(chart, self.hero, trend, len(trends["weeks"]), height=84).pack(fill="both", expand=True, pady=(2, 0))

        tabs = tk.Frame(self.frame, bg=COLORS["bg"])
        tabs.pack(fill="x", pady=(12, 0))
        segmented(tabs, ["Stats", "Guide"], self.view,
                  lambda view: self.app.open_hero(self.hero, self.mode, self.band, push=False, view=view)).pack(side="left")
        if self.view == "Guide":
            self.show_guide(guide, b)
        else:
            self.show_stats(b, stats)

    def show_guide(self, guide, b):
        """A simple overview: what kind of hero this is, what players build, and the four abilities."""
        if not guide:
            self.message("No guide for this hero yet: it isn't in the game's hero data.")
            return
        color = images.hero_color(self.hero)
        top = tk.Frame(self.frame, bg=COLORS["bg"])
        top.pack(fill="x", pady=(10, 0))
        top.columnconfigure(0, weight=3, uniform="guide")
        top.columnconfigure(1, weight=2, uniform="guide")
        play_outer, play = section(top, "Playstyle")
        play_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        label(play, guide["summary"], size=11, bg="card", justify="left", wraplength=620).pack(anchor="w")
        facts = tk.Frame(play, bg=COLORS["card"])
        facts.pack(anchor="w", pady=(12, 0))
        for n, (name, value) in enumerate(guide["facts"]):
            row, column = divmod(n, 3)
            label(facts, name.upper(), size=8, color="dim", bold=True, bg="card").grid(row=row * 2, column=column, sticky="w", padx=(0, 34))
            label(facts, value, size=10, bg="card").grid(row=row * 2 + 1, column=column, sticky="w", padx=(0, 34), pady=(0, 8))

        build_outer, build = section(top, "What players build")
        build_outer.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        if guide["build"]:
            bar = tk.Canvas(build, height=14, bg=COLORS["card"], highlightthickness=0)
            bar.pack(fill="x")

            def draw_split(event=None):
                bar.delete("all")
                x, width = 0.0, bar.winfo_width()
                for slot in ("weapon", "vitality", "spirit"):
                    share = guide["build"].get(slot, 0)
                    if share:
                        bar.create_rectangle(x, 0, x + share * width, 14, fill=ITEM_SLOT_COLORS[slot], outline=COLORS["card"])
                        x += share * width
            bar.bind("<Configure>", draw_split)
            legend = tk.Frame(build, bg=COLORS["card"])
            legend.pack(anchor="w", pady=(6, 10))
            for slot in ("weapon", "vitality", "spirit"):
                if guide["build"].get(slot):
                    label(legend, f"{slot.title()} {guide['build'][slot]:.0%}", size=9, bold=True, bg="card",
                          color=ITEM_SLOT_COLORS[slot]).pack(side="left", padx=(0, 12))
        if b.get("items"):
            label(build, "Most bought (hover for details)", size=9, color="dim", bg="card").pack(anchor="w", pady=(0, 6))
            shelf = tk.Frame(build, bg=COLORS["card"])
            shelf.pack(anchor="w")
            for n, item in enumerate(b["items"][:10]):
                tile = tk.Label(shelf, image=images.item_icon(item, 30), bg=COLORS["card"])
                tile.grid(row=n // 5, column=n % 5, padx=(0, 6), pady=(0, 6))
                tooltip(tile, item_tooltip_text(item, None, self.hero))

        abilities_outer, abilities = section(self.frame, "Abilities")
        abilities_outer.pack(fill="x", pady=(12, 0))
        grid = tk.Frame(abilities, bg=COLORS["card"])
        grid.pack(fill="x")
        grid.columnconfigure((0, 1), weight=1, uniform="abilities")
        for n, a in enumerate(guide["abilities"]):
            cell = tk.Frame(grid, bg=COLORS["card"])
            cell.grid(row=n // 2, column=n % 2, sticky="nsew", padx=(0, 20) if n % 2 == 0 else (0, 0), pady=(0, 14))
            tk.Label(cell, image=images.ability_icon(a["image"], 46, color), bg=COLORS["card"]).pack(side="left", anchor="n", padx=(0, 12))
            text = tk.Frame(cell, bg=COLORS["card"])
            text.pack(side="left", fill="x", expand=True)
            head = tk.Frame(text, bg=COLORS["card"])
            head.pack(anchor="w")
            label(head, f"{n + 1}  {a['name']}", size=11, bold=True, bg="card",
                  color=images.readable(color)).pack(side="left")
            chips = (["ULTIMATE"] if n == 3 else []) + ([f"{a['cooldown']:.0f}s cooldown"] if a["cooldown"] else []) \
                + ([f"{a['charges']:.0f} charges"] if a["charges"] and a["charges"] > 1 else [])
            for chip in chips:
                pill(head, chip, COLORS["button"], size=8, text_color=COLORS["text"]).pack(side="left", padx=(8, 0))
            label(text, a["text"], size=9, color="dim", bg="card", justify="left", wraplength=440).pack(anchor="w", pady=(2, 0))
        label(self.frame, "Built from the game's own hero and ability data and what players buy; nothing here is written by hand.",
              size=9, color="faint").pack(anchor="w", pady=(8, 0))
        self.app.set_status(f"{self.hero} · guide")

    def show_stats(self, b, stats):
        columns = tk.Frame(self.frame, bg=COLORS["bg"])
        columns.pack(fill="x", pady=(10, 0))  # not expand: the rank chart sits right below, not at the bottom
        for c in range(3):
            columns.columnconfigure(c, weight=1, uniform="hero")
        for c, (title, matchups) in enumerate((("Best matchups", b["best"]), ("Toughest matchups", b["toughest"]))):
            box_outer, box = card(columns, padding=14)
            box_outer.grid(row=0, column=c, sticky="nsew", padx=(0, 8) if c == 0 else 8)
            label(box, title.upper(), size=9, color="dim", bold=True, bg="card").pack(anchor="w")
            if matchups is None:
                self.unavailable(box, "matchups")
                continue
            label(box, f"vs its {b['average_win_rate']:.1%} average", size=9, color="faint", bg="card").pack(anchor="w", pady=(0, 8))
            for m in matchups:
                row = tk.Frame(box, bg=COLORS["card"])
                row.pack(fill="x", pady=3)
                hero_label(row, m["enemy_hero"], "card", size=26, color=COLORS["text"]).pack(side="left")
                kind = "good" if m["vs_average"] > 0 else "bad"
                pill(row, f"{m['vs_average'] * 100:+.1f}", MATCHUP_COLORS[kind], size=9).pack(side="right")
                label(row, f"{m['win_rate']:.1%}", bg="card").pack(side="right", padx=10)
                bind_click(row, lambda h=m["enemy_hero"]: self.app.open_hero(h, self.mode, self.band))

        items_outer, items = card(columns, padding=14)
        items_outer.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        label(items, "MOST-BOUGHT ITEMS", size=9, color="dim", bold=True, bg="card").pack(anchor="w")
        if b["items"] is None:
            self.unavailable(items, "items")
        else:
            label(items, "win rates run high for expensive late items", size=9, color="faint", bg="card").pack(anchor="w", pady=(0, 8))
        for item in b["items"] or []:
            row = tk.Frame(items, bg=COLORS["card"])
            row.pack(fill="x", pady=2)
            tk.Label(row, image=images.item_icon(item, 22), bg=COLORS["card"]).pack(side="left", padx=(0, 9))
            label(row, item["name"], bg="card").pack(side="left")
            label(row, f"{item['win_rate']:.0%}", bg="card", color="dim").pack(side="right")
            tooltip(row, item_tooltip_text(item, stats["games"] if stats else None, self.hero))
        if b["items"]:
            legend = tk.Frame(items, bg=COLORS["card"])
            legend.pack(anchor="w", pady=(10, 0))
            for slot, color in ITEM_SLOT_COLORS.items():
                pill(legend, slot.title(), color, size=8).pack(side="left", padx=(0, 4))

        if b["by_rank"] is None and self.mode == "Normal":
            ranks_outer, ranks = card(self.frame, padding=12)
            ranks_outer.pack(fill="x", pady=(12, 0))
            label(ranks, "WIN RATE BY RANK", size=9, color="dim", bold=True, bg="card").pack(anchor="w")
            self.unavailable(ranks, "win rate by rank")
        if b.get("by_rank"):
            ranks_outer, ranks = card(self.frame, padding=12)
            ranks_outer.pack(fill="x", pady=(12, 0))
            label(ranks, "WIN RATE BY RANK", size=9, color="dim", bold=True, bg="card").pack(anchor="w")
            label(ranks, f"normal matches at each rank · faded bars have under {LOW_SAMPLE_GAMES:,} games",
                  size=9, color="faint", bg="card").pack(anchor="w")
            rank_bars(ranks, b["by_rank"]).pack(fill="x", pady=(6, 0))
        self.app.set_status(f"{self.hero} · click a matchup to open that hero")


class MatchPage(Page):
    """A finished match. Overview: result, your game, the lead chart and both scoreboards.
    Performance: how each player's stats compare with others on the same hero, with the stand-outs."""
    nav = None

    def build(self, match_id: int, view: str = "Overview"):
        self.match_id, self.view = match_id, view
        self.progress = None  # while waiting for the data: (the label saying how it's going, its text)
        game = self.app.post_game
        just_ended = game is not None and (game.match_id or 0) == match_id
        if just_ended and game.screen and not game.ready:
            self.show_screen_review(game)  # the end screen's numbers, until the full data arrives
            return
        if just_ended and not game.done:
            self.show_waiting(game)  # the app checks for it every minute and redraws this page
            return
        self.message(f"Loading match {match_id}...")

        def work():
            review = match_review(match_id, self.app.hero_names_by_id(), get_me())
            review["team_ranks"] = [deadlock_api.badge_name(b) for b in review["team_badges"]]
            me = review.get("me")
            if me:  # only your build is shown, so only its icons are needed
                items = deadlock_api.fetch_items()
                by_name = {item["name"]: item for item in items.values()}  # reviews saved before icons have no ids
                me["items"] = [dict(items.get(i.get("id")) or by_name.get(i["name"], {}), **i) for i in me["items"]]
                assets.load_many((i.get("image") for i in me["items"]), assets.ITEM_MAX_SIDE)
            return review, self.app.avatars.download(p.get("avatar_url") for p in review["players"])

        def failed(error):
            self.clear(self.frame)
            self.heading(f"Match {match_id}")
            self.message(str(error) + "\n\nOpen this match in game (its end screen, or from your match history) and the app "
                         "reads how everyone played straight from the screen." if isinstance(error, MatchUnavailable)
                         else f"Couldn't load this match ({error}).")
            self.app.set_status(f"Match {match_id} couldn't be loaded")
        self.app.run_task(work, lambda result: self.show(*result), failed)

    def switch_view(self, view: str):
        self.app.navigate(MatchPage, push=False, match_id=self.match_id, view=view)

    def show_screen_review(self, game):
        """Straight after a match: how everyone played, from the numbers on the end screen. The full
        review (build, net-worth chart, accuracy) replaces it once the API has the match."""
        r = self.review = game.screen
        me = r.get("me")
        self.my_team = me["team"] if me else 0
        self.view, self.score_slot = "Performance", None
        outer, header = card(self.frame, padding=14)
        outer.pack(fill="x")
        won = None if not me or r["winning_team"] is None else r["winning_team"] == me["team"]
        result, color = {True: ("VICTORY", "win"), False: ("DEFEAT", "loss"), None: ("MATCH OVER", "text")}[won]
        label(header, result, size=24, heading=True, color=color, bg="card").pack(side="left")
        if me:
            hero_label(header, me["hero"], "card", size=34, font_size=13).pack(side="left", padx=18)
        facts = [r["mode"]] + ([f"{r['minutes']:.0f} min"] if r["minutes"] else []) + ["read from the end-of-match screen"]
        label(header, " · ".join(facts), color="dim", bg="card").pack(side="left", padx=(6, 0))
        if self.match_id:
            label(header, f"match {self.match_id}", size=9, color="faint", bg="card").pack(side="right")
        note = label(self.frame, self.screen_note(game), size=9, color="faint")
        note.pack(anchor="w", pady=(8, 0))
        self.progress = note, self.screen_note
        self.body = tk.Frame(self.frame, bg=COLORS["bg"])
        self.body.pack(fill="both", expand=True)
        self.message("Comparing everyone's stats with other players on the same heroes...", self.body)
        self.load_ratings()
        self.app.set_status("Match over · how everyone played, from the end screen")

    @staticmethod
    def screen_note(game) -> str:
        if not game.match_id:
            return "The match ID couldn't be read, so this is what the end screen shows."
        if not game.done:
            return (f"Your build, the net-worth chart and accuracy are added here when the full match data is ready "
                    f"(checked {game.checks} time{'s' if game.checks != 1 else ''}).")
        return "The full match data isn't available yet: try Review this match later."

    @staticmethod
    def waiting_progress(game) -> str:
        minutes = int((time.time() - game.ended_at) // 60)
        since = "just now" if minutes < 1 else f"{minutes} min ago"
        progress = f"Match ended {since} · checked {game.checks} time{'s' if game.checks != 1 else ''}"
        return progress + (f" · {game.last_error}" if game.last_error else "")

    def show_progress(self, game):
        """Another check came back "not ready": only the progress line changes, so only it is redrawn."""
        if self.progress:
            widget, text = self.progress
            widget.configure(text=text(game))

    def show_waiting(self, game):
        """Just after a match: its data isn't ready yet. Shows the lobby from the scoreboard meanwhile."""
        outer, header = card(self.frame, padding=14)
        outer.pack(fill="x")
        label(header, "MATCH OVER", size=24, heading=True, bg="card").pack(side="left")
        label(header, f"match {self.match_id}", size=9, color="faint", bg="card").pack(side="right")
        body_outer, body = card(self.frame, padding=16)
        body_outer.pack(fill="x", pady=(10, 0))
        label(body, "Getting the match data...", size=14, heading=True, bg="card").pack(anchor="w")
        label(body, "A match's full data appears a few minutes after it ends. This page fills in by itself "
                    "when it's ready, with how you played on your hero.", color="dim", bg="card",
              justify="left", wraplength=900).pack(anchor="w", pady=(4, 8))
        progress = label(body, self.waiting_progress(game), size=9, color="faint", bg="card", justify="left", wraplength=900)
        progress.pack(anchor="w")
        self.progress = progress, self.waiting_progress

        lobby = self.app.lobby
        if lobby and lobby.get("match_id") == self.match_id and lobby["results"]:
            columns = tk.Frame(self.frame, bg=COLORS["bg"])
            columns.pack(fill="x", pady=(10, 0))
            for c, (team, title) in enumerate(TEAM_TITLES.items()):
                columns.columnconfigure(c, weight=1, uniform="team")
                team_outer, box = section(columns, title)
                team_outer.grid(row=0, column=c, sticky="nsew", padx=(0, 8) if c == 0 else (8, 0))
                for r in (r for r in lobby["results"] if r["team"] == team):
                    row = tk.Frame(box, bg=COLORS["card"])
                    row.pack(fill="x", pady=1)
                    hero_label(row, r["hero"], "card", size=22).pack(side="left")
                    label(row, r["player"][:24], color="dim", bg="card").pack(side="left", padx=10)
        self.app.set_status(f"Match {self.match_id} is over · waiting for its data")

    def show(self, r: Dict[str, Any], downloaded):
        self.app.avatars.store(downloaded)
        self.clear(self.frame)
        self.review = r
        me = r.get("me")
        self.my_team = me["team"] if me else 0

        # Header: result, hero, match facts
        outer, header = card(self.frame, padding=14)
        outer.pack(fill="x")
        if me:
            result, color = ("VICTORY", "win") if me["won"] else ("DEFEAT", "loss")
            label(header, result, size=24, heading=True, color=color, bg="card").pack(side="left")
            hero_label(header, me["hero"], "card", size=34, font_size=13).pack(side="left", padx=18)
        else:
            label(header, f"Match {r['match_id']}", size=22, heading=True, bg="card").pack(side="left")
        facts = f"{r['mode']} · {'ranked' if r['ranked'] else 'unranked'} · {r['minutes']:.0f} min · {when(r['start_time'])}"
        label(header, facts, color="dim", bg="card").pack(side="left", padx=(6, 0))
        label(header, f"match {r['match_id']}", size=9, color="faint", bg="card").pack(side="right")

        tabs = tk.Frame(self.frame, bg=COLORS["bg"])
        tabs.pack(fill="x", pady=(10, 0))
        segmented(tabs, ["Overview", "Performance"], self.view, self.switch_view).pack(side="left")
        self.body = tk.Frame(self.frame, bg=COLORS["bg"])
        self.body.pack(fill="both", expand=True)
        if self.view == "Performance":
            self.message("Comparing everyone's stats with other players on the same heroes...", self.body)
        else:
            self.show_overview(r)
        self.load_ratings()
        self.app.set_status(f"Match {r['match_id']} · click a player to open their page")

    def show_overview(self, r: Dict[str, Any]):
        me, my_team = r.get("me"), self.my_team
        self.score_slot = None
        summary = " ".join(story(r))
        if summary:
            label(self.body, summary, size=11, bg="bg", justify="left", wraplength=1100).pack(anchor="w", pady=(10, 0))

        # Your game: lobby place and comparison with your usual on this hero
        if me:
            yours_outer, yours = card(self.body, padding=12)
            yours_outer.pack(fill="x", pady=(10, 0))
            title = tk.Frame(yours, bg=COLORS["card"])
            title.pack(fill="x", pady=(0, 6))
            label(title, "YOUR GAME", size=9, color="dim", bold=True, bg="card").pack(side="left")
            self.score_slot = tk.Frame(title, bg=COLORS["card"])  # the performance score, once it's loaded
            self.score_slot.pack(side="right")
            tiles = tk.Frame(yours, bg=COLORS["card"])
            tiles.pack(fill="x")
            stats = [("K / D / A", f"{me['kills']} / {me['deaths']} / {me['assists']}", "kda", None)]
            stats += [(name, f"{me[key]:,}", key, r["vs_usual"].get(key)) for name, key, _ in REVIEW_STATS]
            players = len(r["players"])
            for c, (name, value, key, vs) in enumerate(stats):
                tiles.columnconfigure(c, weight=1, uniform="tiles")
                tile = tk.Frame(tiles, bg=COLORS["card"])
                tile.grid(row=0, column=c, sticky="nw")  # top-aligned: K/D/A has one line less
                label(tile, name.upper(), size=8, color="faint", bold=True, bg="card").pack(anchor="w")
                label(tile, value, size=16, heading=True, bg="card").pack(anchor="w")
                place = r["places"][key]
                label(tile, f"{ordinal(place)} of {players} in the lobby", size=9,
                      color="win" if place <= 3 else "dim", bg="card").pack(anchor="w")
                if vs is not None:
                    label(tile, f"{vs:+.0%} vs your {me['hero']} average", size=9,
                          color="win" if vs >= 0 else "loss", bg="card").pack(anchor="w")
            if me["items"]:
                build = tk.Frame(yours, bg=COLORS["card"])
                build.pack(fill="x", pady=(10, 0))
                label(build, "Final build", size=9, color="dim", bold=True, bg="card").pack(side="left", padx=(0, 8))
                for item in me["items"]:
                    item_tile(build, item, "card").pack(side="left", padx=(0, 4))

        # Net worth lead over the match, from your team's side
        if r["networth_lead"]:
            chart_outer, chart = card(self.body, padding=10)
            chart_outer.pack(fill="x", pady=(10, 0))
            sign = 1 if my_team == 0 else -1
            lead = [(minute, sign * diff) for minute, diff in r["networth_lead"]]
            final = lead[-1][1]
            title = "NET WORTH LEAD" + (" · your team" if me else " · team 1")
            label(chart, f"{title}   (final {final:+,.0f})", size=9, color="dim", bold=True, bg="card").pack(anchor="w")
            lead_chart(chart, lead).pack(fill="x", pady=(4, 0))

        # Both scoreboards
        columns = tk.Frame(self.body, bg=COLORS["bg"])
        columns.pack(fill="both", expand=True, pady=(10, 0))
        for c, team in enumerate((my_team, 1 - my_team)):
            columns.columnconfigure(c, weight=1, uniform="teams")
            frame = tk.Frame(columns, bg=COLORS["bg"])
            frame.grid(row=0, column=c, sticky="nsew", padx=(0, 8) if c == 0 else (8, 0))
            team_players = sorted((p for p in r["players"] if p["team"] == team), key=lambda p: -p["net_worth"])
            won = team == r["winning_team"]
            title = ("Your team" if me and team == my_team else "Enemy team" if me else f"Team {team + 1}")
            rank = f" · avg rank {r['team_ranks'][team]}" if r["team_ranks"][team] else ""
            head = tk.Frame(frame, bg=COLORS["bg"])
            head.pack(fill="x", pady=(0, 4))
            label(head, title, size=13, heading=True, color="friendly" if c == 0 else "enemy").pack(side="left")
            label(head, f"{'won' if won else 'lost'}{rank}", color="win" if won else "loss").pack(side="left", padx=10)
            for p in team_players:
                p["kda_text"] = f"{p['kills']}/{p['deaths']}/{p['assists']}"
            data_table(frame, [
                ("name", "Player", 120, lambda v: v[:16], "w"),
                ("kda_text", "K/D/A", 70, str, "center"),
                ("net_worth", "Souls", 60, lambda v: f"{v / 1000:.1f}k", "center"),
                ("damage", "Damage", 60, lambda v: f"{v / 1000:.1f}k", "center"),
                ("healing", "Healing", 60, lambda v: f"{v / 1000:.1f}k", "center"),
            ], team_players, height=6, hero_key="hero",
                tag=lambda p: "me" if me and p["account_id"] == me["account_id"] else "",
                on_click=lambda p: self.app.open_player(p["account_id"]))

    # --- performance
    def load_ratings(self):
        """Rate everyone after the page is shown: one request per hero (~3 s the first time)."""
        self.ratings_key = ("ratings", self.match_id, self.review.get("source", "api"))  # screen and API differ
        cached = self.app.cache.get(self.ratings_key)
        if cached:
            self.ratings_ready(cached)
            return
        names = self.app.hero_names_by_id()
        self.app.run_task(lambda: rate_match(self.review, names), self.ratings_ready, self.ratings_failed)

    def ratings_failed(self, error):
        if self.view == "Performance":
            self.clear(self.body)
            self.unavailable(self.body, "the performance ratings", bg="bg")

    def ratings_ready(self, rated: Dict[str, Any]):
        self.app.cache[self.ratings_key] = rated
        self.rated = rated
        players = self.review["players"]
        me = self.review.get("me")
        mine = next((i for i, p in enumerate(players) if me and p["account_id"] == me["account_id"]), None)
        if self.view == "Performance":
            self.show_performance(mine)
        elif self.score_slot is not None and mine is not None and rated["ratings"][mine]:
            rating = rated["ratings"][mine]
            text = f"{rating['verdict'].upper()} · {rating['score']}"
            badge = pill(self.score_slot, text, score_color(rating["score"]), size=9)
            badge.pack(side="right")
            bind_click(badge, lambda: self.switch_view("Performance"))
            tooltip(badge, f"How your stats compare with other {players[mine]['hero']} players "
                           f"(50 = a typical game). Click for the details.")

    def show_performance(self, selected: int = None):
        players, ratings = self.review["players"], self.rated["ratings"]
        if selected is None or not ratings[selected]:  # not your match: start with the best-rated player
            rated = [i for i, rating in enumerate(ratings) if rating]
            if not rated:
                self.clear(self.body)
                self.unavailable(self.body, "the performance ratings", bg="bg")
                return
            selected = max(rated, key=lambda i: ratings[i]["score"] or 0)
        self.clear(self.body)
        grid = tk.Frame(self.body, bg=COLORS["bg"])
        grid.pack(fill="both", expand=True, pady=(10, 0))
        grid.columnconfigure(0, weight=3, uniform="perf")
        grid.columnconfigure(1, weight=2, uniform="perf")
        detail_outer, self.detail = card(grid, padding=16)
        detail_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        everyone_outer, everyone = card(grid, padding=14)
        everyone_outer.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        label(everyone, "EVERYONE'S GAME", size=9, color="dim", bold=True, bg="card").pack(anchor="w")
        label(everyone, "Each player's stats against others on the same hero: 50 is a typical game. "
                        "Click a row for details, a name for their page.", size=9, color="faint", bg="card", justify="left",
              wraplength=380).pack(anchor="w", pady=(0, 6))
        me = self.review.get("me")
        for team in (self.my_team, 1 - self.my_team):
            title = ("Your team" if me and team == self.my_team else "Enemy team" if me else f"Team {team + 1}")
            head = tk.Frame(everyone, bg=COLORS["card"])
            head.pack(fill="x", pady=(8, 2))
            label(head, title, size=11, heading=True, bg="card",
                  color="friendly" if team == self.my_team else "enemy").pack(side="left")
            if self.review["winning_team"] is not None:
                won = team == self.review["winning_team"]
                label(head, "won" if won else "lost", bg="card", color="win" if won else "loss").pack(side="left", padx=8)
            members = sorted((i for i, p in enumerate(players) if p["team"] == team),
                             key=lambda i: -((ratings[i] or {}).get("score") or -1))
            for i in members:
                row = tk.Frame(everyone, bg=COLORS["selected"] if i == selected else COLORS["card"])
                row.pack(fill="x", pady=1)
                rating = ratings[i]
                score = rating["score"] if rating else None
                pill(row, f"{score}" if score is not None else "-", score_color(score), size=9).pack(side="right", padx=6, pady=3)
                hero_label(row, players[i]["hero"], row["bg"], size=22).pack(side="left", padx=(4, 8), pady=2)
                bind_click(row, lambda i=i: self.show_performance(i))
                # The name opens their page instead: made after binding the row, so a click does one or the other.
                # Unlinked end-screen players (no lobby captured that match) get a name search, like lobby cards
                name = label(row, players[i]["name"][:20], color="link", bg=row["bg"])
                name.pack(side="left")
                p = players[i]
                bind_click(name, lambda p=p: self.app.open_player(p["account_id"]) if p.get("account_id")
                           else self.app.search(p["name"]))
                tooltip(name, "Open their page" if p.get("account_id") else "Search for this name")
        self.show_rating(selected)

    def show_rating(self, i: int):
        p, rating = self.review["players"][i], self.rated["ratings"][i]
        me = self.review.get("me")
        box = self.detail
        hero = p["hero"]
        title = tk.Frame(box, bg=COLORS["card"])
        title.pack(fill="x")
        hero_label(title, hero, "card", size=40, font_size=15).pack(side="left")
        who = "Your game" if me and p["account_id"] == me["account_id"] else p["name"][:24]
        label(title, who, color="dim", bg="card").pack(side="left", padx=12, pady=(8, 0))
        score = tk.Frame(title, bg=COLORS["card"])
        score.pack(side="right")
        label(score, f"{rating['score']}", size=28, heading=True, bg="card",
              color=score_color(rating["score"])).pack(side="right")
        label(score, rating["verdict"], size=13, bold=True, bg="card",
              color=score_color(rating["score"])).pack(side="right", padx=10, pady=(10, 0))
        low, high = self.rated["window"]
        band = "all ranks" if self.rated["band"] == "All ranks" else self.rated["band"]
        length = f"in {low}-{high} minute matches" if low is not None else "in matches of any length"
        label(box, f"Compared with {hero} players at {band}, {length}, "
                   f"over the last 30 days. The score averages souls, damage, KDA, deaths and objective damage.",
              size=9, color="faint", bg="card", justify="left", wraplength=620).pack(anchor="w", pady=(6, 10))

        stand_outs = [("▲", r, "win") for r in rating["strengths"]] + [("▼", r, "loss") for r in rating["weaknesses"]]
        for arrow, r, color in stand_outs:
            label(box, f"{arrow}  {r['label']}: {r['text']}, {compared_text(r)} of {hero} players", size=11,
                  bold=True, color=color, bg="card").pack(anchor="w", pady=1)
        if not stand_outs:
            label(box, f"Nothing stood out: a typical game on {hero}.", size=11, color="dim", bg="card").pack(anchor="w")

        table = tk.Frame(box, bg=COLORS["card"])
        table.pack(fill="x", pady=(14, 0))
        for c, (text, weight) in enumerate((("STAT", 3), ("THIS GAME", 1), ("AGAINST OTHER " + hero.upper() + " PLAYERS", 3),
                                            ("TYPICAL", 1))):
            table.columnconfigure(c, weight=weight)
            label(table, text, size=8, color="faint", bold=True, bg="card").grid(row=0, column=c, sticky="w", pady=(0, 4))
        for n, r in enumerate(rating["rows"], start=1):
            label(table, r["label"], bg="card").grid(row=n, column=0, sticky="w", pady=3)
            label(table, r["text"], bold=True, bg="card").grid(row=n, column=1, sticky="w", padx=(0, 10))
            cell = tk.Frame(table, bg=COLORS["card"])
            cell.grid(row=n, column=2, sticky="w")
            percentile_bar(cell, r["good"], r["percentile"], width=150).pack(side="left")
            label(cell, compared_text(r), size=9, bg="card",
                  color=score_color(r["good"]) if r["good"] is not None else "dim").pack(side="left", padx=8)
            label(table, r["median_text"], color="dim", bg="card").grid(row=n, column=3, sticky="w")


def rank_bars(parent, by_rank, height: int = 120) -> tk.Canvas:
    """One bar per rank, up from a 50% line when above it (green) and down when below (red)."""
    canvas = tk.Canvas(parent, height=height, bg=COLORS["card"], highlightthickness=0)

    def draw(event=None):
        canvas.delete("all")
        width = canvas.winfo_width()
        if width < 50:
            return
        middle = (height - 30) / 2 + 4               # leave room below for the rank names
        biggest = max(abs(r["win_rate"] - 0.5) for r in by_rank) or 0.01
        slot = width / len(by_rank)
        canvas.create_line(0, middle, width, middle, fill=COLORS["faint"], dash=(2, 3))
        canvas.create_text(2, middle - 2, text="50%", anchor="sw", fill=COLORS["faint"], font=("Segoe UI", 8))
        for n, r in enumerate(by_rank):
            x = slot * n + slot / 2
            bar = (r["win_rate"] - 0.5) / biggest * (middle - 16)
            color = COLORS["win"] if bar >= 0 else COLORS["loss"]
            faded = r["games"] < LOW_SAMPLE_GAMES   # few games: less reliable, so drawn lighter
            canvas.create_rectangle(x - slot * 0.3, middle, x + slot * 0.3, middle - bar, fill=color, outline="",
                                    stipple="gray50" if faded else "")
            canvas.create_text(x, middle - bar - (8 if bar >= 0 else -8), text=f"{r['win_rate']:.1%}",
                               fill=COLORS["text"], font=("Segoe UI", 8, "bold"))
            canvas.create_text(x, height - 18, text=r["name"], fill=COLORS["dim"], font=("Segoe UI", 8))
            canvas.create_text(x, height - 6, text=f"{r['games']:,}", fill=COLORS["faint"], font=("Segoe UI", 7))
    canvas.bind("<Configure>", draw)  # redraw on resize
    return canvas


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def lead_chart(parent, lead, height: int = 70) -> tk.Canvas:
    """A small area chart of a (minute, lead) series: above the line = ahead, below = behind."""
    canvas = tk.Canvas(parent, height=height, bg=COLORS["card"], highlightthickness=0)

    def draw(event=None):
        canvas.delete("all")
        width = canvas.winfo_width()
        if width < 10:
            return
        end_minute = lead[-1][0] or 1
        biggest = max(abs(v) for _, v in lead) or 1
        middle = height / 2

        def point(minute, value):
            return minute / end_minute * (width - 4) + 2, middle - value / biggest * (middle - 4)
        points = [point(0, 0)] + [point(m, v) for m, v in lead]
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            # each segment filled down to the middle line, green while ahead and red while behind
            color = COLORS["win"] if (y1 + y2) / 2 <= middle else COLORS["loss"]
            canvas.create_polygon(x1, middle, x1, y1, x2, y2, x2, middle, fill=color, outline="", stipple="gray50")
            canvas.create_line(x1, y1, x2, y2, fill=color, width=2)
        canvas.create_line(0, middle, width, middle, fill=COLORS["faint"], dash=(2, 3))
        canvas.create_text(4, 2, text=f"+{biggest / 1000:.0f}k", anchor="nw", fill=COLORS["faint"], font=("Segoe UI", 8))
        canvas.create_text(4, height - 2, text=f"-{biggest / 1000:.0f}k", anchor="sw", fill=COLORS["faint"], font=("Segoe UI", 8))
        canvas.create_text(width - 4, height - 2, text=f"{end_minute:.0f} min", anchor="se", fill=COLORS["faint"], font=("Segoe UI", 8))
    canvas.bind("<Configure>", draw)  # redraw whenever the window (and so the canvas) is resized
    return canvas


class PlayerPage(Page):
    nav = None

    def build(self, account_id: int, mode: str = "All", nav: str = None):
        self.nav = nav
        self.account_id, self.mode = account_id, mode
        self.message("Loading player...")

        def work():
            profile = player_profile(account_id, self.app.hero_names_by_id(), mode)
            if profile["heroes"]:
                assets.load(images.hero_card_url(profile["heroes"][0]["hero"]), assets.PORTRAIT_MAX_SIDE)  # main hero's portrait
            return profile, self.app.avatars.download([profile["avatar_url"]])
        self.app.run_task(work, lambda result: self.show(*result))

    def show(self, p: Dict[str, Any], downloaded):
        self.app.avatars.store(downloaded)
        self.clear(self.frame)
        me = get_me()
        is_me = bool(me and me["account_id"] == p["account_id"])

        # Header: who they are, with their most-played hero's portrait on the right
        outer, header = card(self.frame, padding=16)
        outer.pack(fill="x")
        tk.Label(header, image=self.app.avatars.get(p["avatar_url"], 92, ring=COLORS["accent"]),
                 bg=COLORS["card"]).pack(side="left")
        main = p["heroes"][0]["hero"] if p["heroes"] else None
        portrait = images.hero_card(main, 110) if main else None
        if portrait:
            showcase = tk.Frame(header, bg=COLORS["card"])
            showcase.pack(side="right", padx=(16, 0))
            tk.Label(showcase, image=portrait, bg=COLORS["card"]).pack()
            label(showcase, f"Main: {main}", size=9, color="dim", bg="card").pack()
        actions = tk.Frame(header, bg=COLORS["card"])
        actions.pack(side="right", anchor="n")
        if p.get("profile_url"):
            button(actions, "Steam profile", lambda: webbrowser.open(p["profile_url"])).pack(anchor="e")
        if is_me:
            label(actions, "This is your account", size=9, color="accent", bg="card").pack(anchor="e", pady=(10, 0))
        else:
            button(actions, "Set as my account", lambda: self.set_as_me(p)).pack(anchor="e", pady=(8, 0))

        info = tk.Frame(header, bg=COLORS["card"], padx=18)
        info.pack(side="left", fill="both", expand=True)
        name_row = tk.Frame(info, bg=COLORS["card"])
        name_row.pack(anchor="w")
        label(name_row, p["name"], size=22, heading=True, bg="card").pack(side="left")
        if is_me:
            pill(name_row, "YOU", BADGE_COLORS["you"], size=9).pack(side="left", padx=(12, 0), pady=(8, 0))
        rp = rank_pill(name_row, p.get("rank"), size=10)
        if rp:
            rp.pack(side="left", padx=(8, 0), pady=(8, 0))
        recent = f" · {p['recent_30d']} in the last 30 days" if p.get("recent_30d") is not None else ""
        label(info, f"{p['total_matches']:,} recorded matches{recent}", color="dim", bg="card").pack(anchor="w", pady=(2, 8))
        chips = tk.Frame(info, bg=COLORS["card"])
        chips.pack(anchor="w")
        for m in p["modes"]:
            pill(chips, f"{m['mode']}  {m['games']:,} games · {m['win_rate']:.0%} WR", COLORS["button"],
                 size=9, text_color=COLORS["text"]).pack(side="left", padx=(0, 6))
        if p.get("rank_progress"):  # fits beside the avatar and portrait, so the page doesn't grow
            rp = p["rank_progress"]
            line = label(info, rp["text"], size=10, color={1: "win", -1: "loss", 0: "dim"}[rp["change"]], bg="card")
            line.pack(anchor="w", pady=(8, 0))
            tooltip(line, rp["tip"])

        rows = 13  # table rows that fit in the window, under one of the two cards
        if is_me:
            self.progress_card(p["progress"])
        else:
            self.history_card(p, me)

        # Frequent teammates: loaded after the page is on screen, so they never delay it
        self.mates_row = tk.Frame(self.frame, bg=COLORS["bg"])
        self.mates_row.pack(fill="x", pady=(10, 0))
        label(self.mates_row, "Plays most with", size=10, color="dim", bold=True).pack(side="left", padx=(2, 10))
        self.mates_loading = label(self.mates_row, "loading...", color="faint")
        self.mates_loading.pack(side="left")

        def load_mates():
            mates = teammates(p["account_id"])
            return mates, self.app.avatars.download(m.get("avatar_url") for m in mates)
        self.app.run_task(load_mates, lambda result: self.show_mates(*result))

        # Mode switch, then the two tables side by side
        row = tk.Frame(self.frame, bg=COLORS["bg"])
        row.pack(fill="x", pady=(12, 8))
        label(row, "Hero stats", size=14, heading=True).pack(side="left")
        segmented(row, list(MATCH_TYPES), self.mode, self.switch_mode).pack(side="left", padx=14)
        segmented(row, ["All", "Wins", "Losses"], "All", self.set_result).pack(side="right")
        self.filters = tk.Frame(row, bg=COLORS["bg"])  # the hero filter chip and how many matches are shown
        self.filters.pack(side="right", padx=10)
        label(row, "Matches", size=14, heading=True).pack(side="right", padx=(12, 0))

        tables = tk.Frame(self.frame, bg=COLORS["bg"])
        tables.pack(fill="both", expand=True)
        tables.columnconfigure(0, weight=11, uniform="tables")
        tables.columnconfigure(1, weight=10, uniform="tables")
        left, right = tk.Frame(tables, bg=COLORS["bg"]), tk.Frame(tables, bg=COLORS["bg"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        if p["heroes"]:
            data_table(left, [
                ("games", "Games", 60, str, "center"),
                ("win_rate", "Win rate", 70, pct, "center"),
                ("kda", "KDA", 55, lambda v: f"{v:.1f}", "center"),
                ("damage_per_min", "Dmg/min", 70, lambda v: f"{v:,.0f}", "center"),
                ("last_played", "Last played", 85, when, "center"),
            ], list(p["heroes"]), height=rows, hero_key="hero", on_click=lambda r: self.set_hero(r["hero"]))
        else:
            kind = "" if self.mode == "All" else self.mode.lower() + " "
            self.message(f"No recorded {kind}matches.", left)

        for m in p["history"]:
            m["kda_text"] = f"{m['kills']}/{m['deaths']}/{m['assists']}"
            m["result"] = "Win" if m["won"] else "Loss"
        self.history, self.matches_box, self.rows = p["history"], right, rows
        self.hero_filter, self.result_filter = None, "All"
        self.show_matches()
        self.app.set_status(f"{p['name']} · click a hero to see only their matches, or a match for its post-game review")

    def set_hero(self, hero):
        self.hero_filter = hero
        self.show_matches()

    def set_result(self, result):
        self.result_filter = result
        self.show_matches()

    def show_matches(self):
        """The match list under the page's filters: the mode switch (shared with the hero table), the hero
        picked in the hero table and the result switch. Covers every recorded match, not only the newest."""
        self.clear(self.matches_box)
        self.clear(self.filters)
        shown = filter_matches(self.history, self.mode, self.hero_filter, self.result_filter)
        if self.hero_filter:
            chip = pill(self.filters, f"✕  {self.hero_filter}", COLORS["button"], size=10, text_color=COLORS["text"])
            chip.pack(side="left", padx=(0, 8))
            bind_click(chip, lambda: self.set_hero(None))
            tooltip(chip, "Show every hero's matches again")
        label(self.filters, f"{len(shown):,} of {len(self.history):,}", color="dim").pack(side="left")
        if shown:
            data_table(self.matches_box, [
                ("start_time", "When", 70, when, "center"),
                ("result", "Result", 55, str, "center"),
                ("kda_text", "K/D/A", 70, str, "center"),
                ("type", "Type", 90, str, "center"),
            ], shown, height=self.rows, tag=lambda m: "win" if m["won"] else "loss", hero_key="hero",
                on_click=lambda m: self.app.open_match(m["match_id"]))
        else:
            self.message("No matches with these filters.", self.matches_box)

    def progress_card(self, progress: Dict[str, Any]):
        """Your last 20 normal matches against the 20 before, and any change bigger than chance."""
        outer, box = card(self.frame, padding=10)
        outer.pack(fill="x", pady=(10, 0))
        summary, changes = progress_texts(progress)
        if summary and progress.get("series"):  # packed first, on the right: beside both lines, so no taller
            form_chart(box, progress["series"], PROGRESS_GAMES,
                       lambda s: self.app.open_match(s["match_id"])).pack(side="right", padx=(12, 0))
        top = tk.Frame(box, bg=COLORS["card"])
        top.pack(fill="x")
        label(top, "Your form", size=10, color="dim", bold=True, bg="card").pack(side="left", padx=(0, 10))
        if not summary:
            label(top, f"Shows once you have {2 * PROGRESS_GAMES} recorded normal matches.", color="faint", bg="card").pack(side="left")
            return
        label(top, f"Last {PROGRESS_GAMES} normal matches vs the {PROGRESS_GAMES} before: {summary}",
              bg="card").pack(side="left")
        line = tk.Frame(box, bg=COLORS["card"])
        line.pack(fill="x", pady=(4, 0))
        if not changes:
            label(line, "No change bigger than the usual ups and downs between games.", size=9, color="dim", bg="card").pack(side="left")
        for n, (text, better) in enumerate(changes):
            label(line, ("" if n == 0 else "·  ") + text, size=9, color="win" if better else "loss", bg="card").pack(side="left", padx=(0, 6))
        tooltip(line, "Clear changes only: bigger than twice the variation you'd expect between two runs of "
                      f"{PROGRESS_GAMES} games. Per hero, it compares your last {PROGRESS_GAMES} games on that hero with the {PROGRESS_GAMES} before.")

    def history_card(self, p: Dict[str, Any], me):
        """Your record with this player (loaded after the page is shown) and your note on them."""
        outer, box = card(self.frame, padding=10)
        outer.pack(fill="x", pady=(10, 0))
        top = tk.Frame(box, bg=COLORS["card"])
        top.pack(fill="x")
        label(top, "Your history", size=10, color="dim", bold=True, bg="card").pack(side="left", padx=(0, 10))
        record = label(top, "loading..." if me else "Set your account to see your record with them.",
                       color="faint", bg="card")
        record.pack(side="left")

        def show_record(r):
            record.config(text=history_text(r), fg=COLORS["text"])
            if r and r["last_match"]:
                link = label(top, "Last match together  >", size=9, color="link", bg="card", cursor="hand2")
                link.pack(side="left", padx=(12, 0))
                link.bind("<Button-1>", lambda event: self.app.open_match(r["last_match"]))
        if me:
            self.app.run_task(lambda: history.record_with(p["account_id"], history.met_before(me)), show_record,
                              lambda error: record.config(text="Couldn't load your record with them."))

        row = tk.Frame(box, bg=COLORS["card"])
        row.pack(fill="x", pady=(8, 0))
        label(row, "Note", size=10, color="dim", bold=True, bg="card").pack(side="left", padx=(0, 10))
        entry = ctk.CTkEntry(row, height=30, corner_radius=8, border_width=1, font=(FONT, 10),
                             placeholder_text="Only on this PC, shown on their lobby card. e.g. \"plays safe, ganks mid\"",
                             fg_color=COLORS["button"], border_color=COLORS["card_border"],
                             text_color=COLORS["text"], placeholder_text_color=COLORS["faint"])
        entry.pack(side="left", fill="x", expand=True)
        saved = history.get_note(p["account_id"])
        if saved:
            entry.insert(0, saved)

        def save(event=None):
            try:
                history.save_note(p["account_id"], p["name"], entry.get())
            except OSError as e:
                self.app.set_status(f"Couldn't save the note: {e}")
                return
            self.app.set_status("Note saved." if entry.get().strip() else "Note removed.")
        entry.bind("<Return>", save)
        button(row, "Save", save).pack(side="left", padx=(8, 0))

    def show_mates(self, mates, downloaded):
        self.app.avatars.store(downloaded)
        self.mates_loading.destroy()
        if not mates:
            label(self.mates_row, "no frequent teammates on record", color="faint").pack(side="left")
            return
        for m in mates:
            outer, inner = card(self.mates_row, padding=5, hoverable=True)
            outer.pack(side="left", padx=(0, 8))
            tk.Label(inner, image=self.app.avatars.get(m.get("avatar_url"), 26), bg=COLORS["card"]).pack(side="left")
            name = m["name"] if len(m["name"]) <= 16 else m["name"][:15] + "…"  # long names would push cards off-screen
            label(inner, f" {name}", size=10, bold=True, bg="card").pack(side="left")
            label(inner, f"  {m['games']} games · {m['win_rate']:.0%}", size=9, color="dim", bg="card").pack(side="left", padx=(0, 4))
            outer.after_idle(lambda outer=outer, m=m: bind_click(outer, lambda: self.app.open_player(m["account_id"])))

    def switch_mode(self, mode: str):
        self.app.open_player(self.account_id, mode=mode, nav=self.nav, push=False)

    def set_as_me(self, p):
        set_me(p["name"], p["account_id"])
        self.app.set_status(f"Saved: you are {p['name']}. You'll be identified exactly in every lobby.")
        self.app.open_player(p["account_id"], mode=self.mode, nav=self.nav, push=False)


class PatchesPage(Page):
    """Deadlock's update notes and announcements, in full, from Steam (patches.py). Pick a hero to see
    only the updates that changed them, and only those lines."""
    nav = "patches"

    def build(self, hero: str = None, selected: int = None):
        self.hero, self.selected = hero, selected
        self.head = self.heading("Patches", "Deadlock's update notes, from Steam")
        self.body = tk.Frame(self.frame, bg=COLORS["bg"])
        self.body.pack(fill="both", expand=True)
        self.message("Loading the update notes...", self.body)

        def failed(error):
            self.clear(self.body)
            self.unavailable(self.body, "the update notes from Steam", bg="bg")
        self.app.run_task(news, self.show, failed)

    def show(self, items):
        self.clear(self.body)
        heroes = sorted(self.app.hero_names_by_id().values())
        dropdown(self.head, ["All changes"] + heroes, self.hero or "All changes",
                 lambda h: self.app.navigate(PatchesPage, push=False, hero=None if h == "All changes" else h)).pack(side="right")
        label(self.head, "Only changes to", color="dim").pack(side="right", padx=8)
        rows = []
        for n, item in enumerate(items):
            lines = lines_about(item["lines"], self.hero)
            changes = sum(kind != "heading" for kind, _ in lines)
            if self.hero and not changes:
                continue
            rows.append({"n": n, "date": item["date"], "title": item["title"], "changes": changes, "lines": lines})
        if not rows:
            self.message(f"No changes to {self.hero} in the last {len(items)} announcements.", self.body)
            return
        chosen = next((r for r in rows if r["n"] == self.selected), rows[0])
        self.body.columnconfigure(0, weight=2, uniform="patches")
        self.body.columnconfigure(1, weight=5, uniform="patches")
        left, right = tk.Frame(self.body, bg=COLORS["bg"]), tk.Frame(self.body, bg=COLORS["bg"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.body.rowconfigure(0, weight=1)
        columns = [("date", "Date", 80, lambda t: time.strftime("%b %d '%y", time.localtime(t)).replace(" 0", " "), "w"),
                   ("title", "Announcement", 230, str, "w")]
        data_table(left, columns, rows, height=20, tag=lambda r: "me" if r is chosen else "",
                   on_click=lambda r: self.app.navigate(PatchesPage, push=False, hero=self.hero, selected=r["n"]))

        outer, box = card(right, padding=14)
        outer.pack(fill="both", expand=True)
        top = tk.Frame(box, bg=COLORS["card"])
        top.pack(fill="x", pady=(0, 8))
        label(top, chosen["title"], size=15, heading=True, bg="card").pack(side="left")
        link = label(top, "Open on Steam  >", size=10, color="link", bg="card", cursor="hand2")
        link.pack(side="right")
        link.bind("<Button-1>", lambda event: webbrowser.open(items[chosen["n"]]["url"]))
        text = tk.Text(box, wrap="word", bg=COLORS["card"], fg=COLORS["text"], font=(FONT, 10), relief="flat",
                       highlightthickness=0, padx=4, spacing1=2, spacing3=2, cursor="arrow")
        scrollbar = ttk.Scrollbar(box, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.tag_configure("heading", font=(HEADING_FONT, 12), foreground=COLORS["accent"], spacing1=10, spacing3=4)
        text.tag_configure("item", lmargin1=6, lmargin2=20)
        text.tag_configure("hero", foreground=COLORS["note"], font=(FONT, 10, "bold"))
        for kind, line in chosen["lines"]:
            text.insert("end", ("•  " if kind == "item" else "") + line + "\n", kind)
        if self.hero:  # the hero's name stands out in every line about them
            start = "1.0"
            while start := text.search(self.hero, start, "end", nocase=True):
                end = f"{start}+{len(self.hero)}c"
                text.tag_add("hero", start, end)
                start = end
        text.configure(state="disabled")  # read-only, but still selectable for copying
        what = f"{len(rows)} updates changed {self.hero}" if self.hero else f"{len(items)} announcements"
        self.app.set_status(f"Patches · {what} · from Steam's news for Deadlock")


LEVEL_COLORS = {"early": BADGE_COLORS["info"], "likely": BADGE_COLORS["history"], "consistent": BADGE_COLORS["you"]}
LEVEL_TIPS = {
    "early": "An early sign: at least 5 matches, and a gap of 1.5+ standard errors (about a 1-in-15 chance of luck alone). "
             "Worth watching, not yet a pattern.",
    "likely": "Likely: at least 8 matches, and a gap of 2+ standard errors (about 1 in 40 by luck alone).",
    "consistent": "A consistent pattern: at least 15 matches, and a gap of 3+ standard errors (about 1 in 700 by luck alone).",
}


class CoachPage(Page):
    """Patterns across your recent matches (coach.py). Summary: your biggest weakness and improvement, what
    else stands out, your stats on your hero, laning and souls. Deaths: the map and how you die. Every finding
    says how sure it is, from its sample size."""
    nav = "coach"
    FRESH_S = 15 * 60  # reuse a loaded report this long; newer matches show up after that
    VIEWS = ["Summary", "Deaths"]

    def build(self, hero: str = None, view: str = "Summary"):
        self.hero, self.view = hero, view
        self.head = self.heading("Coach", f"patterns in your last {COACH_MATCHES} normal matches")
        me = get_me()
        if not me:
            self.message("The Coach looks at your own matches, so it needs your account.\n\n"
                         "Search your Steam name, open your page and click \"Set as my account\".")
            return
        self.body = tk.Frame(self.frame, bg=COLORS["bg"])
        self.body.pack(fill="both", expand=True)
        key = ("coach", me["account_id"])
        loaded_at, data = self.app.cache.get(key, (0, None))
        if data and time.time() - loaded_at < self.FRESH_S:
            self.show(data)
            return
        self.message(f"Reading your last {COACH_MATCHES} matches... the first time takes a few seconds.", self.body)

        def work():
            data, game_map = deadlock_api.parallel(lambda: load_matches(me["account_id"], self.app.hero_names_by_id()), load_map)
            return dict(data, map=game_map)

        def done(data):
            self.app.cache[key] = (time.time(), data)
            self.show(data)

        def failed(error):
            self.clear(self.body)
            self.unavailable(self.body, "your matches", bg="bg")
        self.app.run_task(work, done, failed)

    def show(self, data):
        self.clear(self.body)
        matches = data["matches"]
        if not matches:
            self.message("None of your recent normal matches are stored by the stats site yet.\n"
                         "Matches usually show up a few hours after they're played.", self.body)
            return
        heroes = [h for h, n in Counter(e["me"]["hero"] for e in matches).most_common() if n >= 2]
        hero = self.hero if self.hero in heroes else None
        go = lambda **change: self.app.navigate(CoachPage, push=False, **dict({"hero": hero, "view": self.view}, **change))  # noqa: E731
        dropdown(self.head, ["All heroes"] + heroes, hero or "All heroes",
                 lambda h: go(hero=None if h == "All heroes" else h)).pack(side="right")
        segmented(self.head, self.VIEWS, self.view, lambda v: go(view=v)).pack(side="right", padx=10)
        report = coach_report(matches, hero)
        waiting = f" · {data['waiting']} newer not stored yet" if data["waiting"] else ""
        label(self.head, f"{report['games']} matches{' on ' + hero if hero else ''}{waiting}", color="dim").pack(side="right", padx=6)
        if report["games"] < 8:
            label(self.body, f"Only {report['games']} matches{' on ' + hero if hero else ''}: findings are early signs at most.",
                  size=10, color="note").pack(anchor="w", pady=(0, 6))
        (self.show_deaths if self.view == "Deaths" else self.show_summary)(report, data)
        self.app.set_status(f"Coach · {report['games']} matches · click a finding or a death on the map to open that match")

    def link_example(self, widget, text_part, f):
        """A finding opens the match where it showed most, to see it happen (trends have none: they compare halves)."""
        shown_in = f.get("example")
        if not shown_in:
            return
        bind_click(widget, lambda: self.app.open_match(shown_in["match_id"]))
        tooltip(text_part, f"Click to open the match where this showed most: {when(shown_in['start_time'])} on {shown_in['hero']}")

    @staticmethod
    def death_tip(d) -> str:
        m = d["match"]
        killer = f" by {d['killer']}" if d.get("killer") else ""
        return (f"{when(m['start_time'])} on {m['hero']} · killed{killer} at {d['t'] // 60}:{d['t'] % 60:02d}\n"
                f"{'No teammate near' if d['alone'] else 'With your team'} · click to open the match")

    def finding_row(self, parent, f, wrap: int):
        """One finding: whether to work on it or keep it up, how sure it is, what was seen and what to do."""
        row = tk.Frame(parent, bg=COLORS["card"])
        row.pack(fill="x", pady=3)
        side = tk.Frame(row, bg=COLORS["card"])
        side.pack(side="left", anchor="n", padx=(0, 10))
        pill(side, "WORK ON" if f["kind"] == "work" else "GOING WELL",
             BADGE_COLORS["warn"] if f["kind"] == "work" else BADGE_COLORS["good"], size=10).pack(anchor="w")
        sure = pill(side, LEVEL_WORDS[f["level"]].upper(), LEVEL_COLORS[f["level"]], size=9)
        sure.pack(anchor="w", pady=(3, 0))
        tooltip(sure, f"{LEVEL_TIPS[f['level']]}\nThis one rests on {f['matches']} matches.")
        text = tk.Frame(row, bg=COLORS["card"])
        text.pack(side="left", fill="x")
        label(text, f["text"], bg="card", justify="left", anchor="w", wraplength=wrap).pack(anchor="w")
        if f["tip"]:
            label(text, f["tip"], size=10, color="dim", bg="card", justify="left", anchor="w", wraplength=wrap).pack(anchor="w")
        self.link_example(row, text, f)

    def headline(self, parent, title: str, f, none_text: str):
        outer, box = section(parent, title)
        if not f:
            label(box, "None clear yet", size=13, bold=True, bg="card").pack(anchor="w")
            label(box, none_text, size=10, color="dim", bg="card", justify="left", wraplength=480).pack(anchor="w", pady=(2, 0))
            return outer
        top = tk.Frame(box, bg=COLORS["card"])
        top.pack(fill="x")
        label(top, f["title"], size=13, bold=True, bg="card").pack(side="left")
        sure = pill(top, LEVEL_WORDS[f["level"]].upper(), LEVEL_COLORS[f["level"]], size=9)
        sure.pack(side="left", padx=10)
        tooltip(sure, f"{LEVEL_TIPS[f['level']]}\nThis one rests on {f['matches']} matches.")
        label(box, f["text"], size=10, bg="card", justify="left", wraplength=480).pack(anchor="w", pady=(4, 0))
        if f["tip"]:
            label(box, f["tip"], size=10, color="dim", bg="card", justify="left", wraplength=480).pack(anchor="w", pady=(2, 0))
        self.link_example(outer, box, f)
        return outer

    def show_summary(self, report, data):
        top = tk.Frame(self.body, bg=COLORS["bg"])
        top.pack(fill="x")
        top.columnconfigure((0, 1), weight=1, uniform="headline")
        self.headline(top, "Biggest weakness", report["weakness"],
                      "Nothing you do is clearly behind the players on your heroes or in your lobbies.").grid(
            row=0, column=0, sticky="nsew", padx=(0, 5))
        self.headline(top, "Biggest improvement", report["improvement"],
                      "No stat has moved more than luck would explain between your newer and older matches.").grid(
            row=0, column=1, sticky="nsew", padx=(5, 0))
        shown = {id(report["weakness"]), id(report["improvement"])}
        # 3 (2 with Large text: 3 left only 3 px, and a finding that wraps would overflow): more would push the page past the window
        others = [f for f in report["findings"] if id(f) not in shown][:3 if theme.text_scale == 1 else 2]
        if others:
            outer, box = section(self.body, "What else stands out")
            outer.pack(fill="x", pady=(10, 0))
            for f in others:
                self.finding_row(box, f, wrap=960)

        bottom = tk.Frame(self.body, bg=COLORS["bg"])
        bottom.pack(fill="x", pady=(10, 0))
        bottom.columnconfigure((0, 1), weight=1, uniform="coach")
        outer, box = section(bottom, "Your stats on your hero")
        outer.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        if report["stats"]:
            label(box, f"average over {report['rated']} matches, against players on the same hero, rank and match length",
                  size=9, color="dim", bg="card").pack(anchor="w", pady=(0, 6))
            for s in report["stats"]:
                row = tk.Frame(box, bg=COLORS["card"])
                row.pack(fill="x")
                label(row, s["label"], size=10, bg="card", width=26, anchor="w").pack(side="left")
                percentile_bar(row, s["good"], s["good"], width=150).pack(side="left", padx=(0, 8))
                label(row, compared_text({"good": s["good"]}), size=10, color=score_color(s["good"]), bg="card").pack(side="left")
        else:
            label(box, "The comparison numbers didn't load this time.", size=10, color="dim", bg="card").pack(anchor="w")
        outer, box = section(bottom, "Laning and souls")
        outer.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        lane = report.get("laning")
        if lane:
            label(box, f"Last hits by minute {lane['minute']}: {lane['rate']:.0%} of the creeps you could have taken",
                  size=10, bg="card").pack(anchor="w")
            label(box, f"{lane['lobby_rate']:.0%} for the players in your lobbies · {lane['denies']:.1f} denies · "
                       f"{lane['net_worth']:,.0f} souls at minute {lane['minute']}", size=10, color="dim", bg="card").pack(anchor="w", pady=(0, 10))
        label(box, "SOULS FROM (you · lobbies)", size=9, color="dim", bold=True, bg="card").pack(anchor="w", pady=(0, 4))
        sources = tk.Frame(box, bg=COLORS["card"])
        sources.pack(anchor="w")
        names = {"lane": "Lane creeps", "jungle": "Jungle camps", "kills": "Killing heroes", "objectives": "Objectives",
                 "other": "Other (treasure, denies)"}
        for n, (key, title) in enumerate(names.items()):
            mine, theirs = report["sources"].get(key, (None, None))
            label(sources, title, size=10, bg="card", width=22, anchor="w").grid(row=n, column=0, sticky="w")
            label(sources, pct(mine), size=10, bold=True, bg="card", width=5, anchor="e").grid(row=n, column=1)
            label(sources, f"  ·  {pct(theirs)}", size=10, color="dim", bg="card").grid(row=n, column=2, sticky="w")

    def show_deaths(self, report, data):
        d = report["deaths"]
        middle = tk.Frame(self.body, bg=COLORS["bg"])
        middle.pack(fill="x")
        if data.get("map"):
            outer, box = section(middle, "Where you die")
            outer.pack(side="left", fill="y", padx=(0, 10))
            death_map(box, data["map"]["image"], data["map"]["radius"], d["points"], size=300,
                      on_click=lambda death: self.app.open_match(death["match"]["match_id"]), tip=self.death_tip).pack()
            legend = tk.Frame(box, bg=COLORS["card"])
            legend.pack(anchor="w", pady=(6, 0))
            label(legend, "●", color=COLORS["loss"], bg="card").pack(side="left")
            label(legend, f" no teammate within {ALONE_UNITS:,} units   ", size=9, color="dim", bg="card").pack(side="left")
            label(legend, "●", color="#f5b942", bg="card").pack(side="left")
            label(legend, " with your team", size=9, color="dim", bg="card").pack(side="left")
        outer, box = section(middle, "How you die")
        outer.pack(side="left", fill="both", expand=True)
        tiles = tk.Frame(box, bg=COLORS["card"])
        tiles.pack(fill="x")
        lobby_per_game = sum(d["lobby_phases"].values())
        for value, title, versus in (
                (f"{d['per_game']:.1f}", "deaths a game", f"{lobby_per_game:.1f} in your lobbies"),
                (pct(d["alone_share"]), "with no teammate near", f"{pct(d['lobby_alone_share'])} in your lobbies"),
                (pct(d["quick_share"]), f"over in {QUICK_DEATH_S} s or less", f"{pct(d['lobby_quick_share'])} in your lobbies"),
                (f"{d['souls_lost_per_game']:,.0f}", "souls lost a game", "")):
            tile = tk.Frame(tiles, bg=COLORS["card"])
            tile.pack(side="left", expand=True, fill="x")
            label(tile, value, size=18, bold=True, bg="card").pack(anchor="w")
            label(tile, title, size=10, bg="card").pack(anchor="w")
            label(tile, versus, size=9, color="dim", bg="card").pack(anchor="w")
        when = tk.Frame(box, bg=COLORS["card"])
        when.pack(fill="x", pady=(14, 0))
        label(when, "WHEN (deaths a game: you · lobbies)", size=9, color="dim", bold=True, bg="card").grid(row=0, column=0, columnspan=3, sticky="w")
        for n, (_, name) in enumerate(PHASES):
            mine, theirs = d["phases"][name], d["lobby_phases"][name]
            cell = tk.Frame(when, bg=COLORS["card"])
            cell.grid(row=1, column=n, sticky="w", padx=(0, 40), pady=(2, 0))
            label(cell, name.capitalize(), size=10, color="dim", bg="card").pack(side="left", padx=(0, 8))
            label(cell, f"{mine:.1f}", size=11, bold=True, bg="card").pack(side="left")
            label(cell, f" · {theirs:.1f}", size=10, color="dim", bg="card").pack(side="left")
        if d["killers"]:
            killers = tk.Frame(box, bg=COLORS["card"])
            killers.pack(fill="x", pady=(14, 0))
            label(killers, "KILLED MOST BY", size=9, color="dim", bold=True, bg="card").pack(anchor="w", pady=(0, 4))
            row = tk.Frame(killers, bg=COLORS["card"])
            row.pack(anchor="w")
            for killer, times in d["killers"]:
                hero_label(row, killer, "card", size=22, font_size=11).pack(side="left")
                label(row, f" {times}×", size=10, color="dim", bg="card").pack(side="left", padx=(0, 18))
            label(killers, "Raw counts: a hero you meet often kills you often. The patterns below allow for that.",
                  size=9, color="faint", bg="card").pack(anchor="w", pady=(4, 0))

        outer, box = section(self.body, "Patterns in how you die")
        outer.pack(fill="x", pady=(10, 0))
        if report["death_findings"]:
            for f in report["death_findings"][:4]:  # 4 fit below the map
                self.finding_row(box, f, wrap=960)
        else:
            label(box, f"No clear pattern in {report['games']} matches: how you die is in line with the players in your lobbies.",
                  size=10, color="dim", bg="card").pack(anchor="w")


class SettingsPage(Page):
    """What happens when the scoreboard opens in game, and what the lobby cards show."""
    nav = "settings"
    WHEN_OPEN = [
        ("pop_up", "Bring the app to the front",
         "Puts the window above others without taking keyboard focus from the game, only where it won't "
         "cover the game: keep the app on another monitor."),
        ("sound", "Play a sound when the lobby is ready", ""),
        ("reshow_same_lobby", "Show the lobby again when nothing changed",
         "Reopening the scoreboard in the same lobby (mid-match, or in Street Brawl, where heroes are "
         "known from the start) jumps back to the Lobby page, without looking anyone up again."),
        ("post_game_review", "Open the match review when a match ends",
         "When the end-of-match scoreboard appears, jumps to that match's review and fills it in once the "
         "match data is ready (usually a few minutes), with how you played on your hero."),
    ]
    CARD_PARTS = [
        ("show_rank", "Rank", ""),
        ("show_hero_stats", "Stats on their current hero", "Games and win rate on the hero they're playing."),
        ("show_kda", "KDA and damage", "A second stat line on their hero."),
        ("show_badges", "Badges", "ON MAIN (their most-played hero), COMFORT PICK (2nd or 3rd), HIGH WR, NEW ON HERO... "
                                  "Hover one for what it means. ID UNSURE and NAME FIXED always show."),
        ("show_history", "Your history with them",
         "FACED 3× · 2-1: matches against them and your wins-losses (ALLY: with them). Plus your notes on them, "
         "written on their player page. Needs your account set."),
        ("show_matchup", "Your matchup", "Your hero against each enemy hero, and popular items against them."),
    ]
    # Presets only set the switches above. WATCH and party pills show either way.
    PRESETS = {"Simple": {"show_rank": True, "show_hero_stats": True, "show_kda": False, "show_badges": False,
                          "show_history": False, "show_matchup": False},
               "Full": {key: True for key, _, _ in CARD_PARTS}}

    def build(self):
        top = self.heading("Settings", "saved on this PC · changes apply right away")
        # Theme and text size apply at start-up (every widget reads them when it's made): one shared note says so
        self.running = {"theme": "Light" if is_light() else "Dark", "text_size": "Large" if theme.text_scale != 1 else "Normal",
                        "app_size": load_settings().get("app_size", "auto").title()}
        self.chosen = dict(self.running)
        size = dropdown(top, theme.APP_SIZES, self.running["app_size"], lambda v: self.choose_look("app_size", v))
        size.configure(width=round(95 * theme.text_scale))
        size.pack(side="right")
        label(top, "Size", color="dim").pack(side="right", padx=(16, 8))
        tooltip(size, "How big the whole app is. Auto suits it to your screen (now "
                      f"{round(theme.fit_scale * (theme.screen[2] if theme.screen else 1) * 100)}% of its size on a 1080p screen); "
                      "pick a size to make it bigger or smaller. It never gets bigger than your screen.")
        segmented(top, ["Normal", "Large"], self.running["text_size"], lambda v: self.choose_look("text_size", v)).pack(side="right")
        label(top, "Text", color="dim").pack(side="right", padx=(16, 8))
        segmented(top, ["Dark", "Light"], self.running["theme"], lambda v: self.choose_look("theme", v)).pack(side="right")
        label(top, "Theme", color="dim").pack(side="right", padx=8)
        self.restart_note = label(top, "", color="accent")
        self.restart_note.pack(side="right", padx=8)
        self.variables = []  # tkinter forgets variables nobody holds
        grid = tk.Frame(self.frame, bg=COLORS["bg"])
        grid.pack(fill="x")
        grid.columnconfigure((0, 1), weight=1, uniform="settings")
        when_outer, when = section(grid, "When the scoreboard opens in game")
        when_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        cards_outer, cards = section(grid, "Lobby cards show")
        cards_outer.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.option(when, "Watch for the scoreboard (auto-detect)",
                    f"Same as the switch at the top. Off: press {HOTKEY_TEXT} in game to capture instead.",
                    self.app.auto_detect, self.app.apply_auto_detect)
        presets = tk.Frame(cards, bg=COLORS["card"])
        presets.pack(fill="x", pady=(0, 12))
        for name in self.PRESETS:
            button(presets, name, lambda n=name: self.apply_preset(n), width=80).pack(side="left", padx=(0, 8))
        label(presets, "Simple: name, hero, rank, games and win rate", size=9, color="dim", bg="card").pack(side="left")
        prefs = get_preferences()
        self.switches = {}
        for parent, options in ((when, self.WHEN_OPEN), (cards, self.CARD_PARTS)):
            for key, title, note in options:
                variable = self.switches[key] = tk.BooleanVar(value=prefs[key])
                self.variables.append(variable)
                self.option(parent, title, note, variable, lambda k=key, v=variable: set_preference(k, v.get()))
        help_outer, help_box = section(grid, "Something went wrong?")
        help_outer.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(16, 0))
        label(help_box, "Copy a diagnostic report and paste it to whoever gave you the app: how it's set up and which "
              "problems it ran into, with no player names. app.log has the full story, including the names in your matches.",
              size=9, color="dim", bg="card", justify="left", wraplength=900).pack(anchor="w", pady=(0, 8))
        buttons = tk.Frame(help_box, bg=COLORS["card"])
        buttons.pack(anchor="w")
        button(buttons, "Copy diagnostic report", self.copy_report, primary=True).pack(side="left", padx=(0, 8))
        button(buttons, "Open log folder", lambda: os.startfile(LOG_DIR)).pack(side="left")
        self.app.set_status("Settings")

    def copy_report(self):
        """Gather the app's own facts here (tk is main-thread only), check the servers on a worker thread, then
        put the report on the clipboard."""
        root = self.app.root
        dpi = ctk.ScalingTracker.get_window_dpi_scaling(root)
        game = game_window.find_window()
        prefs = get_preferences()
        setup = {
            "Screen": f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}"
                      + (f", the app's screen has a {theme.screen[0]}x{theme.screen[1]} work area" if theme.screen else "")
                      + f", Windows display scaling {dpi:.0%}",
            "Window": f"{root.winfo_width()}x{root.winfo_height()}, size {self.running['app_size']}, text {self.running['text_size']}"
                      + (f", sized to {theme.fit_scale:.0%} for the screen" if theme.fit_scale != 1 else "")
                      + f", tk scaling {float(root.tk.call('tk', 'scaling')):.2f}, pixels x{theme.pixel_scale:.2f}"
                      + f", theme {self.running['theme']}",
            "Deadlock": f"running, window {game[2] - game[0]}x{game[3] - game[1]}" if game else "not running",
            "Account set": "yes" if get_me() else "no",
            "Switches": f"auto-detect {'on' if self.app.watching else 'off'}, overlay {'on' if self.app.overlay.get() else 'off'}, "
                        + ", ".join(f"{k} {'on' if v else 'off'}" for k, v in prefs.items()),
        }
        self.app.set_status("Checking the servers for the diagnostic report...")

        def work():
            path = find_tesseract()
            try:
                version = f"{pytesseract.get_tesseract_version(cached=True)} at {path}" if path else "not found"
            except Exception as e:  # say what's wrong instead of failing the report
                version = f"at {path}, but it didn't run ({type(e).__name__})"
            return diagnostics.report(dict(setup, Tesseract=version), os.path.join(LOG_DIR, "app.log"))

        def done(text):
            root.clipboard_clear()
            root.clipboard_append(text)
            self.app.set_status("Diagnostic report copied: paste it into a message (Ctrl+V). It has no player names.")
        self.app.run_task(work, done)

    def choose_look(self, key: str, value: str):
        save_settings({key: value.lower()})
        self.chosen[key] = value
        self.restart_note.config(text="" if self.chosen == self.running else "from the next time you open the app")

    def apply_preset(self, name: str):
        for key, value in self.PRESETS[name].items():
            set_preference(key, value)
            self.switches[key].set(value)

    def option(self, parent, title: str, note: str, variable, command):
        row = tk.Frame(parent, bg=COLORS["card"])
        row.pack(fill="x", pady=(0, 12))
        switch(row, title, variable, command).pack(anchor="w")
        if note:
            label(row, note, size=9, color="dim", bg="card", justify="left", wraplength=430).pack(anchor="w", padx=(40, 0))


class SetupPage(Page):
    nav = "mystats"

    def build(self):
        self.heading("My Stats")
        outer, inner = card(self.frame, padding=20)
        outer.pack(fill="x")
        label(inner, "The app doesn't know which Steam account is yours yet.", size=13, heading=True, bg="card").pack(anchor="w")
        label(inner, "Type your Steam name, open your account, and click \"Set as my account\".\nYou'll then be "
                     "identified exactly in every lobby, your matchup will show, and this tab will open your stats.",
              color="dim", bg="card", justify="left").pack(anchor="w", pady=(6, 14))
        account_finder(inner, self.app).pack(anchor="w")
