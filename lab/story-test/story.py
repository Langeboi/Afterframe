"""Script, characters, objects and scene plans for the 1637 tulip test (second round)."""
STYLE = ("Style: classic newspaper comic strip drawing, loose hand-inked black pen lines of slightly uneven thickness, flat soft colours, "
         "simple uncluttered background, lots of empty space. Setting: Holland in the 1630s, brick houses with stepped gables, wooden furniture, "
         "candles and lanterns, horse carts and sailing ships.")

# Original characters: rounded, minimal and expressive.
DESIGNS = {
    "button": dict(name="Button nose", who="a simple stick figure person with a big smooth round white head, a small round black button nose, "
                   "two small black dot eyes, short eyebrows and one curved black line for a mouth, a short simple coat, thin black stick arms and legs, "
                   "round white mitten hands and round black shoes"),
    "flaps": dict(name="Floppy hat", who="a simple stick figure person with a big smooth oval white head, a small round black nose, two small black dot eyes, "
                  "short eyebrows and one curved black line for a mouth, a soft black cap with two long floppy flaps hanging down beside the face, a short simple coat, "
                  "thin black stick arms and legs, round white mitten hands and round black shoes"),
    "bean": dict(name="Bean head", who="a simple stick figure person with a smooth white bean-shaped head that bulges forward into a big soft rounded nose, "
                 "two small black dot eyes, short eyebrows and one curved black line for a mouth, a few wild strands of hair on top, a short simple coat, "
                 "thin black stick arms and legs, round white mitten hands and round black shoes"),
}
HERO = "a long orange scarf"

SHEET = ("Character design sheet on a plain cream background. The same character three times side by side, full body with space between them: "
         "facing forward with a happy smile, facing forward with a worried frown, and facing sideways with a wide open surprised mouth. "
         "The character is {who}, wearing " + HERO + ". ")

# The word "bulb" alone gave light bulbs, so it is never used on its own, and the model gets a picture to copy.
ROOT = "tulip root, a small brown onion-shaped plant root with dry papery brown skin, little roots at the bottom and a short green sprout on top"
PROP = ("A single object in the centre of a plain cream background: one " + ROOT + ". It is a vegetable-like garden plant, matte and earthy. "
        "Style: classic newspaper comic strip drawing, loose hand-inked black pen lines, flat soft colours.")
PROP_CHECK = "one brown onion-like plant bulb with a green sprout, not glowing, not a light bulb and not a lamp"

# shot: what is seen. root: the picture shows the tulip root. need: what the checker looks for. label/chart: drawn by our own code.
SCENES = [
    dict(line="In the winter of 1637, a single flower bulb could cost more than a house.", label="HOLLAND, 1637", root=True,
         shot="The hero stands on the left with a wide open surprised mouth, both arms at their sides, looking at the {root}, which lies on a red velvet cushion on a small wooden table on the right. One tall brick house stands behind them in the snow.",
         need="exactly one character with a surprised open mouth; one brown onion-like plant bulb on a cushion; a brick house"),
    dict(line="The Dutch were among the richest people in Europe, and they wanted something to show for it.",
         shot="Three characters walk proudly in a row along a harbour with smug smiles, hands empty: the hero in front, then one in a tall black hat, then one in a blue coat with a big white collar. Two wooden sailing ships and an open chest of gold coins are behind them.",
         need="three characters who look different from each other, each with a visible mouth; wooden sailing ships; gold coins"),
    dict(line="Then came the tulip, with petals striped like flames.", label="SEMPER AUGUSTUS",
         shot="One giant white tulip with red flame-like stripes fills the middle of a garden. The hero and one friend in a green coat stand small beside it, looking up with wide open smiles, hands empty.",
         need="one giant tulip with red and white stripes; two small characters with visible open mouths"),
    dict(line="Nobody knew it yet, but those beautiful stripes came from a virus.",
         shot="A red and white striped tulip droops in a clay pot on a wooden table. The hero leans in from the right with a worried frown, one hand holding the handle of a round magnifying glass in front of the flower. A dim room with one candle on the shelf.",
         need="a drooping striped tulip in a pot; one character with a visible frowning mouth, holding a magnifying glass by its handle"),
    dict(line="In winter the bulbs were still in the ground, so people sat in taverns and traded promises on paper.",
         shot="Three characters sit side by side behind a long wooden tavern table, facing us with big open smiles: the hero in the middle holds up one blank sheet of paper with both hands, the other two in a green coat and a blue coat rest their empty hands on the table. Three beer mugs stand on the table in front of them. Candlelight.",
         need="three characters with visible open mouths; the middle one holds a sheet of paper; the beer mugs stand upright on the table and nobody holds one wrongly"),
    dict(line="The same bulb could be sold again and again, without anyone ever seeing it.", root=True,
         shot="A cutaway drawing. The top half shows three characters standing in the snow in a row with sly smiles, the hero in the middle handing one blank sheet of paper to the next. The bottom half shows dark brown soil below their feet, with the {root} buried alone in the middle of the soil.",
         need="three characters above ground with visible mouths; a sheet of paper; one brown onion-like plant bulb buried in the soil below"),
    dict(line="Prices climbed, and then they climbed faster.", chart=True,
         shot="The left half of the picture is an empty plain cream wall. On the right side stand three characters, the hero in front, one in a green coat, one in a blue coat, all looking and pointing up to the left with wide open excited mouths.",
         need="three characters on the right side with visible open mouths, pointing left; the left half is empty"),
    dict(line="Then, one day in February, a seller in Haarlem asked for bids, and nobody said a word.", label="HAARLEM, FEBRUARY 1637", root=True,
         shot="On the right, the hero stands behind a wooden desk with a nervous frown and both hands on the desk. The {root} lies on a small plate on the desk. On the left, three characters in green, blue and grey coats sit on a bench with flat closed mouths, looking away. Cold daylight from a window.",
         need="one character behind a desk with a visible nervous mouth; one brown onion-like plant bulb on the desk; three seated characters with visible mouths"),
    dict(line="Within days, the buyers were gone.", root=True,
         shot="An empty tavern in grey morning light, with two overturned wooden chairs and blank papers on the floor. The hero sits alone at a table with a sad frown, chin resting on both hands. The {root} lies on the table in front of them.",
         need="exactly one sad character with a visible frowning mouth; one brown onion-like plant bulb on the table; overturned chairs"),
    dict(line="And everyone was left with the same question. What is a flower really worth?",
         shot="The hero stands on a small snowy hill at sunset with a small thoughtful smile, one hand holding the green stem of a single red and white striped tulip. Two windmills on the horizon.",
         need="exactly one character with a visible mouth, holding one tulip by its stem; windmills"),
]
NARRATION = " ".join(s["line"] for s in SCENES)


def sheet_prompt(design):
    return SHEET.format(who=DESIGNS[design]["who"]) + STYLE


def scene_prompt(design, scene):
    shot = scene["shot"].format(root=ROOT + ", exactly like the object in image 2")
    return (f"{shot} Every character is drawn like the character in image 1: {DESIGNS[design]['who']}. The hero is the one wearing {HERO}. "
            f"Every face is turned towards us far enough to show its mouth. {STYLE}")
