"""A rule on a SWMM site's state (site_user.toml): a user's withdrawal held the day after the site ran high. For
the engine's tests only."""


def above(state, *, user, key, above, limit):
    """``limit`` (m3 s-1) on the user's coming day when the site's ``key`` at the end of yesterday was above
    ``above``: ``"<site>:outfall:<o>"`` or ``":flooding"`` (m3 over the day), ``":storage:<unit>"`` (depth, m)."""
    return {user: {"limit": float(limit)}} if state.site(key, "site rule") > above else {}
