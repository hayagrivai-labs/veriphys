"""Settings for all tests."""

from hypothesis import settings

# Shared machines pause at any time, so the duration of one example says nothing. Tests of time
# limits measure the time themselves.
settings.register_profile("veriphys", deadline=None)
settings.load_profile("veriphys")
