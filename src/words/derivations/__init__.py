"""Derivational word families (varle): speculation -> speculate, quick -> quickly.

* :mod:`words.derivations.candidates` -- suffix rules proposing relatives by
  spelling (pure, no database).
* :mod:`words.derivations.scan` -- per-sense scan: look the candidates up,
  ask the model, link existing senses and stage missing words.

The staged job is ``workqueue.handlers.words.derivations.VARLE_JOB``; the CLI
is ``agents/varle.py``.
"""
