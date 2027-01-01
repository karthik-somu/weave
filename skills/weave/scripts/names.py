"""The plain name of every command and option (v0.34, docs/proposals/v0-34.md, section 5).

`TABLE` is the one list: the new words, the old command they stand for, the layer, a line of help, and whether only the user may
run it. `read` turns new words into the old command before anything else in loom looks at them, so every guard goes on seeing the
old name. Old names work for good; `mention` tells a person the new one, once.

A module of its own can bring commands without an edit here or in loom.py. It is one of `MODULES`, lies beside this file, and has

    ROWS = [("settings phone on", "[--quiet]", "type the bot's token", 3, True)]     # new words, options, one line of help, layer, only the user
    def command(loom, args): ...

`args` are all the words as typed after `weave`, such as ["settings", "phone", "on"], so that a module with several rows can tell them
apart. `loom` is None outside a project. loom's checks for old commands (a Test copy, a lent Change, a Lead) don't run for them:
a module that changes a project's record sees to that itself. loom has refused an agent already when the row is for the user only.
To stop with a message, raise `names.Problem`. Where a module and the table have the same words, the module's row wins, and among all rows
the one with the most words does."""
from __future__ import annotations

import difflib
import importlib
import json
import re
from pathlib import Path
from typing import NamedTuple

import textio as T

MODULES = ("settings", "phone", "leftovers", "learn_show", "fastest", "far_tests", "backup")
SCRIPTS, CHAT, TERMINAL, MORE = 0, 1, 2, 3          # the layers; SCRIPTS: only weave's own scripts call it, so it has no new name


class Problem(Exception):
    """What a module of its own raises to stop with a message."""


class Row(NamedTuple):
    words: str            # "review accept"; with an option of it: "review accept --note"
    old: str              # "inspect --human pass"; "*" stands for the first plain word that follows
    args: str
    help: str
    layer: int = MORE
    user: bool = False    # only the user may run it; the command itself refuses an agent (with some, once --yes is there)
    option: bool = False
    module: str = ""      # the module that brought it, whose `command` is called
    question: str = ""    # asked once at a terminal, after the command showed what it would do; a yes does it (`Offer`)


USER = True

# ---------------------------------------------------------------- the chat

_CHAT = [
    ("/weave", "[WHAT YOU WANT]", "Plans it. Alone: what is going on, what waits for you, and the next step"),
    ("/weave-run", "", "Builds approved work with you there, and goes on after a pause"),
    ("/weave-autorun", "[now|week|add|stop]", "Works the queue with nobody there. Alone: shows the run, or offers to start one"),
    ("/weave-pause", "", "Starts nothing new"),
    ("/weave-move", "", "Another app or computer: test there, lend a Change, or go on there"),
    ("/unravel", "", "Explains how the code is built"),
    ("/unravel impact", "PART", "What a change to it could break"),
    ("/weave-run challenge", "FEATURE|TICKET", "Looks for the weak points of a plan, or tries to break a built Ticket"),
    ("/weave-run prove", "TICKET|FEATURE", "Runs the product and checks that it works"),
    ("/weave-run release", "FEATURE", "Makes the release checklist"),
    ("/weave pipeline", "", "A pipeline that runs the tests on GitHub"),
    ("/weave decisions", "", "Moves decisions into one place, with a home for each topic"),
    ("/weave remember", '"FACT"', "A fact that every agent should know"),
    ("/weave-map", "[standard|full]", "Shows the Features and the code as a map"),
    ("/weave-settings", "[TOPIC]", "Shows every setting with its value and changes it"),
    ("/weave-help", "", "Opens the Start here page"),
]

# ---------------------------------------------------------------- the eleven of the terminal: `pause` and `resume` are one line

_TERMINAL = {
    "status": "How the project stands; `features`, `usage`, `watch` after it show more",
    "map": "The Features and the code as a map",
    "tasks": "Everything still to do, and whose it is",
    "review": "What waits for you: plans, finished work, Decisions, questions",
    "autorun": "weave works through approved work with nobody there",
    "pause": "Hold the project",
    "resume": "Go on after a pause",
    "copies": "Test copies, lending, making another copy the live one",
    "computers": "Other computers and their Helpers",
    "settings": "Everything that can be changed",
    "update": "Newest version; `weave update --remove` takes weave away",
    "help": "These eleven; `--all` for the rest",
}
TOGETHER = {"pause": ("resume", "Hold the project, go on")}
SHOWN = ("review", "computers", "settings")          # typed alone these stand for no old command: loom.py shows what there is

# ---------------------------------------------------------------- everything: (new words, old command, what follows, help, only the user)
# A line that starts with `--` is an option of the command above it, and `--new=--old` one with another name than before.

_ROWS = [
    ("status", "pattern", "", ""),
    ("--json", "", "the whole state as data"),
    ("--component", "NAME", "what was done on one part of the code"),
    ("status features", "motif", "[FEATURE]", "the product's Features, or the page of one: what it does now, its Changes, ideas"),
    ("--find", "COMPONENT|PATH|WORD...", "which Features are there already, before a new one is planned"),
    ("--components", "A,B", "the parts of the code it belongs to, as the user confirmed them"),
    ("--now", "FILE", "what it does now"),
    ("--idea", "TEXT", "keep an idea on its page"),
    ("--join", "FEATURE...", "these are one Feature; only on the user's yes"),
    ("--apart", "FEATURE...", "these don't belong together, the user says"),
    ("--pull", "URL", "the pull request of a Change"),
    ("--merged", "", "the user says that this Change is merged"),
    ("--reject", "WHY", "the user rejects a built Change"),
    ("--keep", "", "go on with a stopped Change"),
    ("status usage", "skein", "", "what is left of each plan limit, and when it resets"),
    ("status watch", "watch", "[TICKET]", "an autorun's Session live, from its log"),

    ("map", "tapestry --open", "", ""),
    ("--if-new=--show", "", "open it only when it wasn't opened lately"),
    ("--no-launch", "", "only write it and print its address"),
    ("map file", "tapestry", "", "write the page and print where it is"),
    ("map draw", "draft", "", "check the map of the code that was drawn; the options help to draw it"),
    ("--outline", "", "what there is to draw, found by code"),
    ("--new", "", "start a new map"),
    ("--detail", "standard|full", "how detailed the map is"),
    ("--progress", "", "the same for PROGRESS.md"),
    ("--labels", "", "words on the links"),
    ("--routing", "", "add the lines that tell agents to read the map first"),
    ("--cited", "", "how to look for links that code can't find"),
    ("--cite", "FILE", "the links that were found, with the lines that show them"),
    ("--areas", "[FOLDER[=CODE[:KIND]]...]", "propose a home for each topic's decisions"),
    ("--approve", "", "with --areas: the user said yes"),
    ("--offers", "[FOLDER]", "has this project outgrown one document?"),
    ("--objective", "code|decisions", "with --offers: what the plan makes"),
    ("--declined", "", "with --offers: the user said no"),
    ("--nodes", "", "how to look for where things run"),
    ("--node", "FILE", "where things run, as it was found"),

    ("tasks", "creel", "[TASK]", ""),
    ("--json", "", "the list as data"),
    ("--tickets", "ID...", "the Tickets a task was turned into"),
    ("--yours", "PART", "with --tickets: the part that only the user can do"),
    ("--behind", "[ID...]", "with --yours: the Tickets that wait for that part"),
    ("tasks add", "creel --add", "TEXT", "put a task on the list"),
    ("--for", "you|both|agent", "whose it is"),
    ("--asked", "", "the user asked for it"),
    ("tasks plan", "creel --plan", "", "the tasks that could become Tickets"),
    ("tasks keep", "creel * --keep", "TASK WHY", "it stays as it is"),
    ("tasks done", "creel --done", "TASK", "your part is done", USER),
    ("tasks drop", "creel --drop", "TASK", "take it off the list", USER),
    ("tasks merged", "creel --merged", "FEATURE", "this Feature is merged", USER),
    ("tasks in-git", "creel --in-git", "on|off", "may git have the tasks that were added?", USER),

    ("review plan", "thread", "FEATURE", "check the plan of a Feature"),
    ("--approve", "", "say yes to it"),
    ("--proofs", "", "which Tickets could be proved by running the product, and what that costs"),
    ("--stops", "", "where an autorun could need the user"),
    ("review found", "thread --suggested", "[ID]", "problems that reviewers found outside their Ticket"),
    ("--done", "WHY", "it is settled"),
    ("review decisions", "weft", "[FILE]", "Decisions that wait for the user, or record those in a file"),
    ("--note", "FILE", "record the Decisions in this note"),
    ("--accept", "[ID...]", "the user accepts them"),
    ("--leave", "[ID...]", "the user says that they may stay proposed"),
    ("review accept", "inspect --human pass", "ID", "the user accepts finished work"),
    ("review reject", "inspect --human fail", "ID", "the user rejects finished work"),
    ("--note", "FILE", "what is wrong with it"),
    ("--undo", "", "take the work out again, with what rests on it"),
    ("review answer", "snag * --answer", "ID FILE", "the answer to a question that a Ticket waits for"),
    ("review rework", "darn", "ID", "send work back"),
    ("--note", "FILE", "what is to be changed"),
    ("review cancel", "cut", "ID --reason WHY", "cancel a Ticket"),
    ("--reason", "WHY", "why"),
    ("review release", "checklist", "FEATURE", "the checklist for a release"),
    ("--base", "BRANCH", "compare with this one"),
    ("--head", "BRANCH", "the one to release"),

    ("autorun", "treadle", "", ""),
    ("autorun now", "treadle --start now", "[FEATURE...]", "what a run would do now; it starts with --yes"),
    ("--until", "TIME", "when it ends at the latest"),
    ("--only", "AGENT", "use this agent alone"),
    ("--spend", "USD", "what it may cost at most, once the plan limits are used up"),
    ("--on", "WHAT=COMPUTER", "another computer for one kind of work or Change"),
    ("--yes", "", "do it"),
    ("autorun week", "treadle --start week", "[FEATURE...]", "the same, late enough to leave you room before the plan limit resets"),
    ("autorun add", "treadle --add", "FEATURE|ID...", "approved Tickets join the run that goes on; with --yes"),
    ("--next", "", "before the others"),
    ("--yes", "", "do it"),
    ("autorun rule", "treadle --rule", "KEY=VALUE", "change one rule of the run; with --yes"),
    ("--yes", "", "do it"),
    ("autorun challenge", "treadle --attack", "[FEATURE...]", "another agent looks for what would make the run fail"),
    ("autorun timer", "treadle --timer", "", "start the run's timer again, when the system dropped it"),
    ("autorun stop", "treadle --stop", "", "end the run"),

    ("pause", "tie", "", ""),
    ("--reason", "WHY", "why"),
    ("--checkpoint", "", "ask the Sessions that run to save where they are"),
    ("resume", "rethread --resume", "", ""),

    ("copies", "spool --copies", "", ""),
    ("copies move", "spool", "[--to COMPUTER[:FOLDER]]", "plan to go on in another app or on another computer"),
    ("--to", "COMPUTER[:FOLDER]", "where to"),
    ("--volumes", "", "take databases along"),
    ("--also", "PATH", "take this file along too"),
    ("--set-aside", "", "keep the folder that is there under another name"),
    ("--in-place", "", "bring the folder that is there up to date"),
    ("--go", "", "do it", USER),
    ("copies note", "spool --note", "FILE", "what the next Session should know after a move"),
    ("--replace", "", "in place of the note that is there"),
    ("copies unpack", "spool --unpack", "", "put the secret files back that came with a move", USER),
    ("copies set-up", "spool --set-up", "", "run the project's own set-up steps again"),
    ("copies test", "spool --test", "--to COMPUTER[:FOLDER]", "plan a Test copy, while work goes on here"),
    ("--name", "NAME", "what to call it"),
    ("--secrets", "", "also the secret files that the user approves by name"),
    ("--go", "", "make it"),
    ("copies refresh", "spool --refresh", "COPY", "bring a Test copy up to date"),
    ("copies remove", "spool --remove", "COPY", "delete a Test copy"),
    ("--gone", "", "only take it off the list", USER),
    ("copies run", "spool --run", "COPY", "run the project's tests in a Test copy"),
    ("--command", "COMMAND", "this one instead of all tests"),
    ("copies bring", "spool --bring", "COPY", "bring in what was done in a Test copy", USER),
    ("copies live", "spool --live", "[COPY]", "make this copy, or the one named, the live one", USER),
    ("--lost", "", "the live copy is lost"),
    ("copies check", "spool --check-live", "", "does another copy take itself for the live one?"),
    ("copies join", "spool --rejoin", "--to COMPUTER[:FOLDER]", "plan to join two copies that both changed"),
    ("--go", "", "do it", USER),
    ("copies undo", "spool --undo-rejoin", "", "go back to this copy as it was before the two were joined", USER),
    ("copies folder", "spool --folder", "COMPUTER:FOLDER", "where Test copies go on a computer"),
    ("copies auto", "spool --auto", "on|off", "refresh this project's Test copies at each pause"),
    ("copies default", "spool --default", "test|move", "what /weave-move offers first"),
    ("copies main", "spool --main", "yes|no", "is this the computer you mainly use?"),
    ("copies lend", "lend", "[CHANGE]", "a Test copy builds one Change; alone: how far it is"),
    ("--to", "COPY", "which copy"),
    ("--idea", "NAME", "a Change that isn't planned yet"),
    ("--areas", "COMPONENT,...", "the parts of the code it may touch"),
    ("--back", "[COPY...]", "test it here and bring it in"),
    ("--take", "COPY", "take it back early"),
    ("--away", "", "with --take: don't try to reach that copy"),
    ("--widen", "[COPY]", "with --areas: it may touch more"),
    ("--suggest", "", "which Changes could be built where"),
    ("--yes", "", "with --suggest: lend them all"),

    ("computers", "frame", "[COMPUTER]", ""),
    ("--pair", "", "make the code that pairs it", USER),
    ("--through", "folder:PATH|github|herdr", "with --pair: how work travels there"),
    ("--go", "", "copy this project there, and allow its commands", USER),
    ("--off", "", "give it no work"),
    ("--on", "", "it may get work again"),
    ("computers this", "heddle", "", "what this computer does for another one"),
    ("--app", "t3|orca|herdr", "the app its Sessions open in", USER),
    ("computers this join", "heddle --join", "PLACE", "work for another computer", USER),
    ("computers this also", "heddle --also", "PLACE", "one more place where work comes from", USER),
    ("computers this leave", "heddle --leave", "", "work for nobody", USER),
    ("computers this off", "heddle --off", "", "take no work until it is on again"),
    ("computers this on", "heddle --on", "", "take work again", USER),
    ("computers this watch", "heddle --watch", "[TICKET]", "an autorun's Session on this computer live"),

    ("settings project", "warp", "", "set weave up in this project, or bring its files up to date"),
    ("--decisions", "NAME", "this repo holds decisions, not code"),
    ("--records", "NAME=commit|private", "keep a public or shared repo's record in git, or out of it"),
    ("settings detail", "warp --token-mode", "low|high", "use little of the plan, or more for more detail"),
    ("settings repos add", "warp --repo", "NAME=FOLDER", "add a repo to a group of repos"),
    ("settings repos plan", "workspace plan", "[REPO...]", "one folder for repos that belong together"),
    ("--parent", "FOLDER", "the folder that holds them"),
    ("--apply", "", "do it"),
    ("settings repos records", "workspace records", "", "give each repo of an older group its own record"),
    ("--records", "NAME=commit|private", "keep a public or shared repo's record in git, or out of it"),
    ("settings repos adopt", "adopt", "REPO", "move a repo's record into an older group's"),
    ("--clean", "", "and delete it there"),
    ("settings apps", "host", "[APP]", "the agents and apps that weave found here"),
    ("--allow", "", "set this app up"),
    ("settings spending", "guard", "", "what keeps this computer within your plan limits"),
    ("settings spending on", "guard --on", "", "no key and no paid use; with --yes"),
    ("--yes", "", "do it"),
    ("settings spending off", "guard --off", "", "take that away; with --yes"),
    ("--yes", "", "do it"),
    ("settings spending allow", "guard --paid", "AGENT", "this agent may cost money; only when the user asked for it; with --yes"),
    ("--yes", "", "do it"),
    ("settings spending forbid", "guard --unpaid", "AGENT", "this agent may not cost money"),
    ("settings limits", "limits", "", "this computer's processors, memory, and how many Sessions run at once"),
    ("settings limits sessions", "limits --sessions", "NUMBER|auto", "how many Sessions run at once"),
    ("settings merging", "bind --base-merge", "on|off", "may weave merge finished Features into the main branch? Only the user switches it on"),
    ("settings merging on", "bind --base-merge on", "", "let weave merge finished Features into the main branch", USER),
    ("settings secrets", "selvage", "", "which secrets agents could read here"),
    ("settings secrets on", "selvage --on", "", "hide this project's secrets from agents, and try whether each app keeps to it; with --yes", USER),
    ("--leave", "NAME", "not this file, variable or command"),
    ("--also", "NAME", "this one too"),
    ("--yes", "", "do it"),
    ("settings secrets off", "selvage --off", "", "stop hiding them; with --yes", USER),
    ("--yes", "", "do it"),
    ("settings secrets tests", "selvage --approve", "", "which tests may use them; with --yes", USER),
    ("--yes", "", "do it"),
    ("settings secrets try", "selvage --try", "[APP]", "try whether each app keeps them hidden; with --yes", USER),
    ("--yes", "", "do it"),
    ("settings secrets write", "selvage --write", "", "write settings for Claude Code that nothing uses yet"),
    ("settings secrets print", "selvage --print", "[APP]", "what an app's settings would get"),

    ("update", "update", "", ""),
    ("--from", "FILE", "from a release that is already here"),
    ("update --remove", "uninstall", "", "what removing weave from this computer takes away"),
    ("--go", "", "remove it"),
    ("help", "help", "", ""),
    ("help --open", "welcome", "[TOPIC]", "open the Start here page"),
    ("--first", "", "only once on this computer"),

    ("unravel glance", "unravel glance", "[COMPONENT|all]", "explain how the code is built, in short"),
    ("--level", "glance|guide|detail", "how deep"),
    ("--component", "NAME", "the part of the code that a new page is about"),
    ("unravel estimate", "unravel estimate", "COMPONENT|all|flow", "what a deeper explanation would use of the plan"),
    ("unravel new", "unravel new", "guide COMPONENT|flow TITLE", "begin a page"),
    ("unravel check", "unravel check", "guide COMPONENT|flow NAME", "check a page"),
    ("unravel stale", "unravel stale", "", "which pages are out of date"),
    ("unravel impact", "unravel impact", "COMPONENT|FILE...", "what a change could break"),

    ("dispatch", "shuttle", "[ID]", "start work on a Ticket"),
    ("--ready=--frontier", "", "every Ticket that can start now"),
    ("--force", "", "in spite of a warning"),
    ("--no-launch", "", "only print the brief"),
    ("collect", "collect", "[ID...]", "record what the notes of finished work say"),
    ("wait", "wait", "ID...", "wait until a Session reports, then collect"),
    ("--timeout", "SECONDS", "how long at most"),
    ("claim", "pick", "ID", "take a Ticket"),
    ("--alive=--beat", "", "still at work on it"),
    ("checkpoint", "knot", "ID", "save where the work on a Ticket is"),
    ("--note", "FILE", "what is done, and what comes next"),
    ("handover", "splice", "ID", "hand a Ticket over"),
    ("--note", "FILE", "what was done"),
    ("--done", "", "it is finished"),
    ("check", "inspect", "[ID]", "run a Ticket's checks"),
    ("--brief", "", "print the reviewer's brief"),
    ("--review", "pass|fail", "what the review says"),
    ("--note", "FILE", "the review itself"),
    ("--proof", "", "prove it by running the product"),
    ("--feature", "FEATURE", "every proof of a Feature again"),
    ("--no-launch", "", "only print the brief"),
    ("merge", "bind", "[ID]", "merge a Ticket into its Feature"),
    ("--remove-volumes", "PROJECT", "delete the databases of a merged Ticket, after the user's yes"),
    ("block", "snag", "ID", "stop a Ticket"),
    ("--reason", "WHY", "why"),
    ("--clear", "", "it can go on"),
    ("recover", "rethread", "", "free Tickets whose Session is gone, and bring weave's lists up to date"),
    ("refresh", "mend", "", "bring the map, the progress and the guides up to date by code"),
    ("share-fact", "ply", "[FACT]", "a fact that every agent should know"),
    ("compare", "compare", "ACTUAL EXPECTED", "are two sets of numbers the same, within a tolerance?"),
    ("--rtol", "NUMBER", "how far apart, as a share"),
    ("--atol", "NUMBER", "how far apart, as a number"),
    ("get-skill", "fibre", "[SKILL]", "fetch an outside skill"),
    ("--cat", "", "print it"),
    ("--pack", "FOLDER", "keep every skill weave uses, for work without internet"),
    ("--refresh", "", "fetch it again"),
    ("pipeline", "pipeline", "", "a pipeline that runs the tests on GitHub"),
    ("--decide", "planned|later|declined", "what the user said to it"),
    ("--template", "", "print one to start from"),
    ("migrate", "migrate", "[FEATURE]", "give each topic's decisions a home: propose it"),
    ("--repo", "NAME", "in this repo"),
    ("--areas", "FOLDER=CODE:KIND...", "these homes"),
    ("--tickets", "", "write the Tickets for it"),
    ("--move", "", "move the files"),
    ("--links", "", "put the links right"),
    ("--check", "", "is everything there?"),
    ("across-repos", "braid", "[TASK]", "work that spans several repos"),
    ("--title", "TEXT", "what to call it"),
    ("--about", "FILE", "what it is for"),
    ("--part", "REPO=FEATURE", "a repo's part"),
    ("--after", "REPO=REPO,...", "which part comes after which"),
    ("--check", "COMMAND", "what shows that it works together"),
    ("--no-checks", "", "nothing can show it"),
    ("--drop", "REPO", "take a part out"),
    ("--merged", "REPO", "the user says that this part is merged"),
    ("--close", "", "it is finished; only on the user's yes"),
    ("lead", "lead", "[REPO[/AREA]]", "a Session of its own for larger work in one place"),
    ("--about", "FILE", "what it is for"),
    ("--tickets", "NUMBER", "how many you expect"),
    ("--start", "", "only on the user's yes"),
    ("--close", "", "its work is finished"),
    ("--join", "", "its first command"),
    ("--leave", "", "it stops, and another can go on"),
    ("--done", "", "it has finished"),
    ("--note", "FILE", "what the next Session there should know"),
    ("--anyway", "", "though the work is small"),
    ("--no-launch", "", "only print the command"),
    ("manager", "seat", "[AREA]", "which Session manages this repo"),
    ("--take", "", "this one; only when the user says that the other is closed"),
    ("--leave", "", "none"),
]

# New in v0.34, with no old command: breaking.py has them
_NEW = [
    ("challenge", "FEATURE|TICKET", "look for the weak points of a plan, or try to break a built Ticket; changes nothing"),
    ("prove", "TICKET|FEATURE", "run the product on a copy of built work and check that it works; changes nothing"),
]

# Options that v0.34 added to an old command, with no old name: (the command, the option, what follows, help)
_ADDED = [
    ("autorun now", "--in", "t3|orca|herdr|background", "the app its Sessions show in; without it: the one you start it from"),
    ("autorun now", "--copy", "COPY", "start it in this Test copy, for the Change that is lent to it"),
]

# What a person is asked in place of a second run with `--yes` or `--go`, by the old command of the row
_QUESTIONS = {
    "treadle --start now": "Start this run?",
    "treadle --start week": "Start this run?",
    "treadle --add": "Let them join the run?",
    "treadle --rule": "Change this rule?",
    "spool": "Move the project there?",
    "spool --test": "Make this Test copy?",
    "spool --rejoin": "Join the two copies?",
    "lend --suggest": "Lend them all?",
    "guard --on": "Do this?",
    "guard --off": "Do this?",
    "guard --paid": "May it cost money on this computer?",
    "selvage --on": "Do this?",
    "selvage --off": "Stop hiding them?",
    "selvage --approve": "May these commands use the secrets?",
    "selvage --try": "Try it?",
    "uninstall": "Remove weave from this computer?",
}

_SCRIPTS = [
    ("treadle --step", "", "one start of an autorun's script; its timer runs this"),
    ("treadle --root", "FOLDER", "with --step: the project"),
    ("heddle --step", "", "one look for work from the main computer; its timer runs this"),
]


def _table() -> list[Row]:
    out = [Row(w, "", args, text, CHAT) for w, args, text in _CHAT]
    top = None
    for x in _ROWS:
        if x[0].startswith("--"):
            new, _, was = x[0].partition("=")
            out.append(Row(f"{top.words} {new}", f"{top.old} {was or new}", x[1], x[2], user=USER in x[3:], option=True))
            continue
        layer = TERMINAL if x[0] in _TERMINAL else MORE
        if x[0].startswith("review ") and not any(r.words == "review" for r in out):
            out.append(Row("review", "", "", _TERMINAL["review"], TERMINAL))
        if x[0].startswith("settings ") and not any(r.words == "settings" for r in out):
            out.append(Row("settings", "", "", _TERMINAL["settings"], TERMINAL))
        top = Row(x[0], x[1], x[2], x[3] or _TERMINAL[x[0]], layer, USER in x[4:])
        out.append(top)
    out += [Row(w, "", args, text, MORE, module="breaking") for w, args, text in _NEW]
    return [r._replace(question=_QUESTIONS.get(r.old, "")) for r in out] + [Row("", old, args, text, SCRIPTS) for old, args, text in _SCRIPTS]


TABLE = _table()


# ---------------------------------------------------------------- the rows, with those that modules bring

def modules() -> list[str]:
    """Those of `MODULES` that lie beside this file."""
    return [m for m in MODULES if Path(__file__).with_name(f"{m}.py").exists()]


def rows() -> list[Row]:
    """The table, with each module's rows behind the ones they belong to."""
    out = list(TABLE)
    for words, option, args, text in _ADDED:
        at = max(i for i, r in enumerate(out) if r.words == words or r.option and r.words.rpartition(" ")[0] == words)
        out.insert(at + 1, Row(f"{words} {option}", "", args, text, option=True))
    for m in modules():
        for words, args, text, layer, user in getattr(importlib.import_module(m), "ROWS", ()):
            row = Row(words, "", args, text, layer, user, module=m)
            same = [i for i, r in enumerate(out) if r.words == words]
            near = [i for i, r in enumerate(out) if r.words.split()[:1] == words.split()[:1]]
            if same:
                out[same[0]] = row
            else:
                out.insert(near[-1] + 1 if near else len(out) - len(_SCRIPTS), row)
    return out


def takes_a_word(row: Row) -> bool:
    return bool(re.match(r"\[?[^\[-]", row.args))


def needs_a_word(row: Row) -> bool:
    return takes_a_word(row) and not row.args.startswith("[")


# ---------------------------------------------------------------- from what was typed to the old command

class Call(NamedTuple):
    argv: list[str] | None = None     # the old command, as loom's parser reads it
    row: Row | None = None            # a module's row, or one of SHOWN
    say: str = ""                     # nothing to run: print this
    code: int = 0


OLD = {r.old.split()[0] for r in TABLE if r.old}


def _starts(words: list[str], row: Row) -> bool:
    w = row.words.split()
    return words[:len(w)] == w


def read(argv: list[str]) -> Call:
    """What the words after `weave` stand for. Old names come back as they were typed, and no module is loaded for them."""
    if not argv or argv[0] in ("-h", "--help"):
        return Call(["help"])
    if argv[0] in OLD and not any(r.words.split()[0] == argv[0] for r in TABLE if r.words):
        return Call(argv)
    every = [r for r in rows() if r.words and r.layer != CHAT]
    if argv == ["help", "--all"]:
        return Call(say=whole(every))
    commands = [r for r in every if not r.option]
    row = max((r for r in commands if _starts(argv, r)), key=lambda r: len(r.words.split()), default=None)
    rest = argv[len(row.words.split()):] if row else []
    if (at := next((i for i, x in enumerate(argv) if x in ("-h", "--help")), 0)) and (told := about(every, row.words.split() if row else argv[:at])):
        return Call(say=told)
    if argv[0] == "settings" and not (row and row.module) and (shown := _setting(argv, row, every)):
        return shown
    if row and row.module:
        return Call(row=row)
    if row and not rest and row.words in SHOWN:
        return Call(row=row)
    if row and row.old and (rest or not needs_a_word(row)) and (takes_a_word(row) or not rest or rest[0].startswith("-")):
        return Call(old_of(every, row, rest))
    if row and row.old and not rest:
        return Call(say=f"weave: something is missing: weave {row.words} {row.args}", code=2)
    if told := about(every, argv):          # the first words of several commands, such as `settings repos`
        return Call(say=told)
    if argv[0] == "unravel" and len(argv) > 1 and argv[1].startswith("-"):
        return Call(argv)                   # its options may come first, as before
    return Call(say=f"weave: there is no command `weave {' '.join(argv[:3])}`. The nearest is `weave {nearest(every, argv)}`", code=2)


def _setting(argv: list[str], row: Row | None, every: list[Row]) -> Call | None:
    """`weave settings`, a topic alone, or a setting with or without a value: settings.py's, unless a module brought its own
    row for these words. A word behind a topic that has a row in the table goes on to that row."""
    if "settings" not in modules() or not importlib.import_module("settings").takes(argv[1:]):
        return None
    old = old_of(every, row, []) if row and row.old and row.words == " ".join(argv) else None      # what it showed before
    return Call(old, Row("settings", "", "", _TERMINAL["settings"], TERMINAL, module="settings"))


def old_of(every: list[Row], row: Row, rest: list[str]) -> list[str]:
    """The old command of a row, with what followed. An option with a new name gets its old one."""
    renamed = {r.words.split()[-1]: r.old.split()[-1] for r in every if r.option and r.old and r.words.rpartition(" ")[0] == row.words
               and r.words.split()[-1] != r.old.split()[-1]}
    out, words = [], [*rest]
    for x in row.old.split():
        if x != "*":
            out.append(x)
        elif words and not words[0].startswith("-"):
            out.append(words.pop(0))
    return out + [renamed.get(x, x) for x in words]


# ---------------------------------------------------------------- help

def _line(left: str, text: str, width: int, indent: str = "  ") -> str:
    return f"{indent}{left:<{width}}   {text}"


def short() -> str:
    """`weave help`: the eleven commands of the terminal, and nothing else."""
    out, second = [], {b for b, _ in TOGETHER.values()}
    for r in TABLE:
        if r.layer == TERMINAL and r.words not in second:
            other, text = TOGETHER.get(r.words, ("", r.help))
            out.append(_line(f"weave {r.words}" + (f", weave {other}" if other else ""), text, 26))
    return "\n".join(["weave: from what you want to finished, checked work. In the chat of your agent, start with /weave.", "", *out])


def _listed(some: list[Row]) -> list[str]:
    some = [r._replace(help=r.help + " (only you, in your own terminal)") if r.user else r for r in some]
    return [_line(f"--{r.words.rpartition(' --')[2]} {r.args}".rstrip(), r.help, 40, "      ") if r.option else _line(f"weave {r.words} {r.args}".rstrip(), r.help, 44) for r in some]


def whole(every: list[Row]) -> str:
    """`weave help --all`: every command and option."""
    first = {r.words.split()[0] for r in TABLE if r.layer == TERMINAL}
    return "\n".join(["In the chat of your agent:", *(_line(f"{r.words} {r.args}".rstrip(), r.help, 44) for r in TABLE if r.layer == CHAT),
                      "", "In the terminal:", *_listed([r for r in every if r.words.split()[0] in first]),
                      "", "For agents and scripts:", *_listed([r for r in every if r.words.split()[0] not in first]),
                      "", "Only weave's own scripts call these:", *(_line(f"loom {r.old} {r.args}".rstrip(), r.help, 44) for r in TABLE if r.layer == SCRIPTS)])


def about(every: list[Row], words: list[str]) -> str:
    """The commands that begin with these words, or one command with its options. "" when there are none."""
    some = [r for r in every if _starts(r.words.split(), Row(" ".join(words), "", "", ""))]
    one = sum(not r.option for r in some) == 1
    return "\n".join(_listed([r for r in some if one or not r.option]))


# ---------------------------------------------------------------- a word that isn't one

def _near(word: str, known: list[str]) -> str:
    return next(iter(difflib.get_close_matches(word, known, 1, 0.6)), "")


def nearest(every: list[Row], argv: list[str]) -> str:
    """The known command that is most like what was typed, word by word; `help` when nothing is."""
    names = {r.words: r.words.split() for r in every if not r.option}
    got: list[str] = []
    for word in argv:
        nxt = list(dict.fromkeys(w[len(got)] for w in names.values() if w[:len(got)] == got and len(w) > len(got)))
        olds = {} if got else {o: new_name([o]) for o in sorted(OLD) if o not in nxt}
        hit = word if word in nxt else _near(word, [*nxt, *olds])
        if not hit:
            break
        if hit in olds:
            return olds[hit] or "help"
        got.append(hit)
    return " ".join(got) or "help"


# ---------------------------------------------------------------- the new name of an old one

def new_name(argv: list[str]) -> str:
    """The new words for an old command, or "" when it is the same or only for weave's own scripts."""
    have = {x.partition("=")[0] for x in argv} | {x.partition("=")[2] for x in argv if x.startswith("--")} | set(argv)
    if any(r.layer == SCRIPTS and set(r.old.split()) <= have for r in TABLE):
        return ""
    fits = [r for r in TABLE if r.old and r.words and not r.option and r.old.split()[0] == argv[0] and set(r.old.split()) - {"*"} <= have]
    best = max(fits, key=lambda r: len(set(r.old.split()) - {"*"}), default=None)
    return "" if not best or best.words == best.old else best.words


def mention(argv: list[str]) -> str:
    """For a person who typed an old name: the new one, the first time on this computer. It lies with the locks, which
    `loom uninstall` takes away."""
    name = new_name(argv)
    p = Path.home() / ".weave" / "locks" / "names-shown.json"
    try:
        shown = json.loads(T.read(p)) if p.exists() else []
    except (OSError, ValueError):
        shown = []
    if not name or not isinstance(shown, list) or name in shown:
        return ""
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        T.write(p, json.dumps([*shown, name]) + "\n")
    except OSError:
        pass                    # then it is said again
    return f"This is now called `weave {name}`. The old name goes on working."


# ---------------------------------------------------------------- one question instead of a second run

LEADS = re.compile(r"(On the user's yes|To do it|To do it, run it yourself|To lend them all|To make it|Only when the user asked for this in the conversation|"
                   r"the user runs this in their own terminal, once everything above is settled):")
NOT_YET = re.compile(r"before (this Move|it) can run:")


WORD = re.compile(r""";|&&|(?:[^\s'";]+|'[^']*'|"[^"]*")+""")       # one word of a printed command, as sh and PowerShell split it


def second_run(text: str) -> tuple[list[str], str]:
    """The command that a printed line ends with, as its words after `weave`, and its `yes` or `go`. ([], "") unless both are
    certain. Only the place of a word says what it is: the last command of the line, behind `weave` or the path of loom.py, up to
    --yes or --go, which stands outside quotes. So no folder, computer or Feature is taken for a command or an option."""
    words = [(re.sub(r"""'([^']*)'|"([^"]*)\"""", lambda m: m[1] or m[2] or "", m[0]), m[0]) for m in WORD.finditer(LEADS.sub("", text, count=1))]
    cuts = [i for i, (_, raw) in enumerate(words) if raw in (";", "&&")]
    own = words[cuts[-1] + 1:] if cuts else words
    own = own[1:] if own[:1] == [("&", "&")] else own          # PowerShell's way to call a program in quotes
    name = [re.split(r"[\\/]", w)[-1].lower() for w, _ in own[:2]] + ["", ""]
    rest = own[1:] if re.fullmatch(r"(weave|loom)(\.(exe|cmd|py))?", name[0]) else own[2:] if name[1].endswith("loom.py") else []
    end = next((i for i, (_, raw) in enumerate(rest) if re.fullmatch(r"--(yes|go)[,.]?", raw)), None)
    if end is None:
        return [], ""
    return [w for w, raw in rest[:end] if raw != "…"], rest[end][1].strip("-,.")


def _is(argv: list[str], old: list[str]) -> bool:
    """Is `argv` the old command `old`? An option of it is a word of its own, and a plain word stands right behind the one before it."""
    if argv[:1] != old[:1]:
        return False
    options, at = argv[:argv.index("--")] if "--" in argv else argv, 0
    for x in old[1:]:
        if x.startswith("--") and x in options:
            at = options.index(x)
        elif x != "*" and (x.startswith("--") or argv[at + 1:at + 2] != [x]):
            return False
        elif x != "*":
            at += 1
    return True


def row_of(argv: list[str] | None) -> Row | None:
    """The row of an old command: the one that names most of it. None when two with different questions fit alike."""
    fits = [r for r in TABLE if r.old and (r.question or not r.option) and _is(argv or [], r.old.split())]
    best = [r for r in fits if len(r.old.split()) == max(len(x.old.split()) for x in fits)]
    return best[0] if len({r.question for r in best}) == 1 else None


class Offer:
    """Stands for the terminal while a command shows what it would do. Such a command ends by naming its own second run, with `--yes`
    or `--go`: that end is kept back, and `flag` is the word when it came. All else goes on to the terminal at once.
    `argv`: the old command that runs, which a yes runs again."""

    def __init__(self, out, argv: list[str] | None = None):
        self.out, self.argv, self.line, self.end, self.not_yet = out, argv, "", "", False

    def __getattr__(self, name: str):           # `isatty`, `encoding` and the like are the terminal's
        return getattr(self.out, name)

    def write(self, text: str) -> int:
        *lines, self.line = (self.line + text).split("\n")
        for x in lines:
            self.not_yet |= bool(NOT_YET.match(x))
            if self.end or LEADS.search(x):
                self.end += x + "\n"
            else:
                self.out.write(x + "\n")
        return len(text)

    def flush(self) -> None:
        if not self.end:                        # a question of the command's own, which ends no line
            self.out.write(self.line)
            self.line = ""
        self.out.flush()

    def _second(self) -> tuple[str, str]:
        """What was kept back: the text before the second run's name, and that name."""
        at = max((m.start() for m in LEADS.finditer(self.end)), default=len(self.end))
        return self.end[:at], self.end[at:]

    @property
    def flag(self) -> str:
        """"yes", "go", or "" when nothing is offered: there is nothing to change, or something has to be settled first."""
        return "" if self.not_yet else second_run(self._second()[1])[1]

    def question(self) -> str:
        """Of the command that the second run is. "" unless that is certain, and it is the command that a yes runs."""
        words, flag = second_run(self._second()[1])
        row = row_of(read(words).argv) if flag else None
        return row.question if row and (self.argv is None or row_of(self.argv) == row) else ""

    def finish(self) -> str:
        """Print what was kept back, and return the question to ask, or "". With a question, the second run isn't named."""
        ask, text = self.question() if self.flag else "", self.end + self.line
        if ask:
            text = re.sub(r"Nothing has (changed|started)\. ?", "", self._second()[0]).rstrip()
            text += "\n" if text else ""
        self.out.write(text)
        self.out.flush()
        return ask


def offers(argv: list[str]) -> bool:
    """May this old command end with an offer to run it again?"""
    return any(r.question and r.old.split()[0] == argv[0] for r in TABLE)


def clear_yes(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False
