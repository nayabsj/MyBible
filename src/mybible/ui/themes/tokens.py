"""Design-system tokens, kept independent from individual screens."""

LIGHT = {
    "background": "#F5F3EE", "surface": "#FFFEFA", "surface_muted": "#EEECE5",
    "border": "#DDD9CF", "text_primary": "#292A27", "text_secondary": "#686960",
    "text_muted": "#929187", "primary": "#526B5B", "primary_hover": "#435949",
    "primary_subtle": "#E7EDE7", "accent": "#A47D4F", "danger": "#B65D55",
    "success": "#557A60", "warning": "#B7833E",
}

DARK = {
    "background": "#20221F", "surface": "#292C28", "surface_muted": "#333731",
    "border": "#454941", "text_primary": "#EAE9E2", "text_secondary": "#B7B8AE",
    "text_muted": "#898C81", "primary": "#91AA98", "primary_hover": "#A6BBAA",
    "primary_subtle": "#354239", "accent": "#C5A477", "danger": "#D1847B",
    "success": "#8EBA96", "warning": "#D5AA69",
}

THEMES = {"light": LIGHT, "dark": DARK}

# Badge behind a note category; white text reads on all of them in either theme.
CATEGORY_COLORS = {"qt": "#55775E", "worship": "#6F639E", "note": "#74706A"}
