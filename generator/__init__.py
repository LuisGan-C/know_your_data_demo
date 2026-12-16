"""Synthetic data generator for the demo Odoo instance (Phase 2).

Two stages:
  plan  -> pure Python, deterministic (seeded); writes CSVs to data/scenario/
  load  -> replays the plan into the LOCAL demo Odoo through its normal workflows
"""
