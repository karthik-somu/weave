#!/usr/bin/env python3
"""Starts weave's own loom, in the weave folder beside this skill's. A real file and no link: Windows checks a link out of
git as a line of text (ADR-0041)."""
import os
import sys

sys.path[0] = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "weave", "scripts")
import loom  # noqa: E402

sys.exit(loom.main())
