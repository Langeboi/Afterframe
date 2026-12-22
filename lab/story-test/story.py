"""Script, blob characters and scene plans for the 1637 tulip test (third round)."""
STYLE = ("Style: richly detailed storybook illustration, confident dark ink outlines with painterly gouache colour, soft shadows and warm cinematic light, "
         "a deep background full of carefully drawn period detail such as brickwork, wood grain, fabric folds, tiles and shelves. "
         "Setting: Holland in the 1630s, brick houses with stepped gables, leaded windows, candles and lanterns, horse carts and sailing ships.")

# Original characters. Each has its own colour, so crowds never look like copies and the model can tell them apart.
BLOB = ("a soft rounded blob person: one smooth, plump, egg-shaped body in a single colour with no neck and no separate head, a big friendly face directly on the body "
        "with two round black eyes, small eyebrows and a clear mouth, two short soft arms with rounded mitten hands, and two stubby feet in leather shoes")
CAST = {
    "hero": "the yellow blob in a brown wool coat and a long orange scarf",
    "green": "the green blob in a black coat, a white ruff collar and a tall black hat",
    "blue": "the blue blob in a dark red coat with a wide white lace collar",
    "pink": "the pink blob in a teal dress, a white apron and a white linen bonnet",
}
SHEET = ("Character line-up for an illustrated story. Four different blob people stand side by side in a row with space between them, full body, facing forward, "
         "on a plain cream background. From left to right: " + ", ".join(CAST.values()) + f". Every one of them is {BLOB}. All four smile with a visible mouth. " + STYLE.split(" Setting:")[0])
SHEET_CHECK = "four blob characters in a row coloured yellow, green, blue and pink, all wearing clothes, all with eyes and a mouth"

# The word "bulb" alone gave light bulbs, so it is never used on its own, and the models get a picture to copy.
ROOT = "tulip root, a brown onion-shaped plant root with dry papery skin, small roots at the bottom and a short green sprout on top"
PROP = ("A single object in the centre of a plain cream background: one " + ROOT + ". It is matte and earthy, like an onion from a garden. " + STYLE.split(" Setting:")[0])
PROP_CHECK = "one brown onion-like plant bulb with a green sprout, not glowing, not a light bulb and not a lamp"

# How the same story is drawn. steps: how many passes each picture gets. only: draw just these scenes, for the slow setting.
DESIGNS = {
    "qwen-fast": dict(name="Qwen-Image, quick setting", about="20 billion parameters, the largest model that fits. 4 passes per picture.", steps=4, takes=2),
    "ming": dict(name="Ming-Image 0.2", about="6 billion parameters, with a much larger language model reading the scene descriptions. 12 passes per picture.", steps=12, takes=2),
    "qwen-full": dict(name="Qwen-Image, full quality", about="The same model as the quick setting, with 40 double passes per picture. Four scenes only, to see whether the wait is worth it.",
                      steps=40, takes=1, only=(1, 3, 5, 8)),
}

# shot: what is seen, with {hero} and the others filled in. root: the picture shows the tulip root. need: what the checker looks for. label/chart: drawn by our own code.
SCENES = [
    dict(line="In the winter of 1637, a single flower bulb could cost more than a house.", label="HOLLAND, 1637", root=True,
         shot="On a snowy Dutch street at dusk, {hero} stands on the left with a wide open amazed mouth, looking at the {root}, which rests on a red velvet cushion on a carved wooden table on the right. Behind them rises a grand brick canal house with glowing windows, a frozen canal and bare trees.",
         need="one yellow blob with an amazed open mouth; one brown onion-like plant bulb on a red cushion; a brick canal house and snow"),
    dict(line="The Dutch were among the richest people in Europe, and they wanted something to show for it.",
         shot="A busy harbour on a bright morning. {hero}, {green} and {pink} stroll along the quay side by side with proud smiles. An open wooden chest full of gold coins stands on the quay in front of them, between barrels, ropes and bales of cloth. Tall wooden sailing ships and warehouses fill the background.",
         need="a yellow, a green and a pink blob, each with a visible mouth; wooden sailing ships; a chest of gold coins"),
    dict(line="Then came the tulip, with petals striped like flames.", label="SEMPER AUGUSTUS",
         shot="A walled Dutch garden in spring. One enormous white tulip with red flame-like stripes stands in the middle, twice as tall as the characters. {hero} on the left and {blue} on the right look up at it with wide open smiles. Clipped hedges, a brick path, flower beds and a church tower behind.",
         need="one giant tulip with red and white stripes; a yellow blob and a blue blob with visible open mouths; a garden"),
    dict(line="Nobody knew it yet, but those beautiful stripes came from a virus.",
         shot="A dim study with bookshelves, jars and one candle. On the wooden desk a wilting tulip with red and white striped petals droops over the edge of a clay pot. {hero} leans over the desk from the right with a worried frown and studies the flower through a round magnifying glass, holding its wooden handle in one hand.",
         need="a drooping striped tulip in a clay pot; one yellow blob with a visible worried mouth, holding a magnifying glass by its handle"),
    dict(line="In winter the bulbs were still in the ground, so people sat in taverns and traded promises on paper.",
         shot="A crowded warm tavern with low beams, a fireplace, barrels and hanging lanterns. {hero}, {green} and {blue} sit behind a long wooden table, facing us and laughing with open mouths. {hero_short} in the middle holds up one sheet of blank paper with both hands. Three pewter mugs, an inkwell and a pile of blank papers stand on the table.",
         need="a yellow, a green and a blue blob with visible open mouths behind a table; the yellow one holds a sheet of paper; mugs standing on the table"),
    dict(line="The same bulb could be sold again and again, without anyone ever seeing it.", root=True,
         shot="A cutaway view of a winter garden. In the top half, {green}, {hero} and {pink} stand in a row in the snow with sly smiles, and {hero_short} in the middle hands one sheet of blank paper to {pink_short}. In the bottom half is a cross-section of dark soil with stones, worms and thin roots, where the {root} lies buried in the middle.",
         need="a green, a yellow and a pink blob standing in snow with visible mouths; a sheet of paper; one brown onion-like plant bulb buried in the soil below"),
    dict(line="Prices climbed, and then they climbed faster.", chart=True,
         shot="Inside a trading hall with tall windows and wooden panels. A very large blank sheet of parchment in a wooden frame fills the whole left half of the wall. On the right half stand {hero}, {pink} and {blue}, looking at the parchment with wide open excited mouths, and {hero_short} points at it with one arm.",
         need="a large blank framed sheet on the left; a yellow, a pink and a blue blob on the right with visible open mouths"),
    dict(line="Then, one day in February, a seller in Haarlem asked for bids, and nobody said a word.", label="HAARLEM, FEBRUARY 1637", root=True,
         shot="An auction room in cold daylight with leaded windows and wooden panels. On the right {hero} stands behind a tall wooden desk with a nervous frown. The {root} lies on a pewter plate on the desk. On the left {green}, {blue} and {pink} sit on a wooden bench with tightly closed, unhappy mouths and look away.",
         need="a yellow blob behind a desk with a nervous mouth; one brown onion-like plant bulb on a plate; a green, a blue and a pink blob on a bench with visible closed mouths"),
    dict(line="Within days, the buyers were gone.", root=True,
         shot="The same tavern, empty in grey morning light, with overturned wooden chairs, a cold fireplace and blank papers scattered on the floor. {hero} sits alone at a table with a very sad frown and both hands resting on the table. The {root} lies on the table in front of them.",
         need="exactly one yellow blob with a visible sad mouth; one brown onion-like plant bulb on the table; overturned chairs"),
    dict(line="And everyone was left with the same question. What is a flower really worth?",
         shot="A snowy hill at sunset above a wide Dutch landscape with windmills, frozen canals and a distant town. {hero} stands on the hill with a small thoughtful smile and holds the green stem of one red and white striped tulip in one hand.",
         need="exactly one yellow blob with a visible mouth, holding one striped tulip by its stem; windmills"),
]
NARRATION = " ".join(s["line"] for s in SCENES)


def numbers(design):
    return DESIGNS[design].get("only", range(1, len(SCENES) + 1))


def scene_prompt(scene):
    """The scene comes first, then who the characters are, then the style."""
    short = {f"{k}_short": f"the {'yellow' if k == 'hero' else k} blob" for k in CAST}
    shot = scene["shot"].format(root=ROOT + ", exactly like the object in Picture 2", **CAST, **short)
    # Sentences may start with a character.
    shot = ". ".join(part[:1].upper() + part[1:] for part in shot.split(". "))
    return (f"A new scene with the characters from Picture 1. {shot} The characters keep the colours, clothes and body shape they have in Picture 1. "
            f"Each one is {BLOB}. {STYLE}")
