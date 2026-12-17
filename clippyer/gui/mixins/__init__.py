"""Mixins that split MainWindow into cohesive groups of methods.

Each mixin expects to be combined with :class:`clippyer.gui.main_window.MainWindow`;
they only move existing methods out of the window class and call ``self`` attributes
set up there.
"""
