"""Shared materials and helpers for procedural Pulse shots."""


# The last material channel is self illumination.
INK=(.047,.082,.14,0)
BODY=(.105,.18,.26,0)
GUN=(.21,.31,.4,0)
METAL=(.52,.64,.71,0)
SILVER=(.77,.86,.92,0)
COPPER=(.91,.37,.13,0)
GOLD=(.97,.64,.21,0)
PCB=(.029,.30,.29,0)
TEAL=(.035,.52,.57,0)
DIE=(.025,.42,.56,0)
AQUA=(.21,.94,1,1)
LIME=(.75,1,.31,1)
HOT=(1,.43,.12,1)


def mix(a,b,u):
    return a+(b-a)*u


def part(p,name):
    """Mark the same assembly in two shots when recording a transition."""
    return p.group(name) if hasattr(p,"group") else p
