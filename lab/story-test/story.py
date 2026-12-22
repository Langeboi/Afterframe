"""Two stories from different periods, each with its own stick figure cast, for the fourth style test.

The drawing style and the stick figure body stay the same in every story. Hair, clothes and props belong to the story."""
LOOK = ("Style: richly detailed illustrated story, confident dark ink outlines with painterly gouache colour, soft shadows and warm cinematic light, "
        "a deep background full of carefully drawn period detail.")
FIGURE = ("a stick figure person: a round plain white head with two black dot eyes, small eyebrows and a clear mouth, thin black line arms and legs, "
          "and small round white hands. The hair, the hat and the clothes are drawn in full, with real fabric, folds, buttons and trim")

# cast: short name, then the looks that set the character apart. Faces stay simple, so hair and clothes do the work.
STORIES = {
    "tulip": dict(
        name="The tulip crash, Holland 1637", year=1637,
        setting="Holland in the 1630s, brick houses with stepped gables, leaded windows, candles and lanterns, horse carts and sailing ships.",
        cast={
            "merchant": "long curly brown hair, a pointed brown beard and moustache, a wide black hat with a white feather, a black silk doublet with a wide white lace collar, and black knee breeches",
            "weaver": "short messy blond hair under a flat grey wool cap, a patched brown leather jerkin over a rough cream linen shirt, and wooden clogs",
            "widow": "red hair pinned up under a white linen cap, a deep blue wool dress with a large round pleated white ruff collar, and a pearl necklace",
            "innkeeper": "a bald head with a big bushy grey beard, a rolled-up white shirt, a dark green waistcoat and a long stained apron",
        }),
    "crash": dict(
        name="The Wall Street crash, New York 1929", year=1929,
        setting="New York in 1929, stone bank buildings, brass lamps, black Ford-style motor cars, ticker tape machines and candlestick telephones.",
        cast={
            "broker": "black hair combed flat with a side parting, a dark three-piece suit with a gold watch chain across the waistcoat, a stiff white collar and a striped tie",
            "speculator": "neat blond hair swept back, round gold spectacles, a light grey pinstripe double-breasted suit, a blue silk tie and a white pocket handkerchief",
            "shoeshine boy": "untidy ginger hair under a large tweed newsboy cap, a worn brown jacket with patched elbows, braces, short trousers and long socks",
            "secretary": "a short dark bobbed haircut with a fringe, a green cloche hat, a green drop-waist dress and a long string of beads",
        }),
}


def sheet_prompt(story):
    cast = STORIES[story]["cast"]
    people = ". ".join(f"{place}, the {who}, with {looks}" for place, (who, looks) in zip(("First", "Second", "Third", "Fourth"), cast.items()))
    return (f"Character line-up for an illustrated story set in {STORIES[story]['name'].split(', ')[1]}. Four different characters stand side by side in a row with space between them, "
            f"full body, facing forward, on a plain cream background. From left to right: {people}. Every one of them is {FIGURE}. All four smile with a visible mouth. {LOOK}")


def sheet_check(story):
    return "four stick figure characters in a row with round white heads, eyes, mouths and thin line arms and legs. " + "; ".join(f"{who}: {looks}" for who, looks in STORIES[story]["cast"].items())


# The word "bulb" alone gave light bulbs, so it is never used on its own, and the models get a picture to copy.
ROOT = "tulip root, a brown onion-shaped plant root with dry papery skin, small roots at the bottom and a short green sprout on top"
PROP = ("A single object in the centre of a plain cream background: one " + ROOT + ". It is matte and earthy, like an onion from a garden. " + LOOK)
PROP_CHECK = "one brown onion-like plant bulb with a green sprout, not glowing, not a light bulb and not a lamp"

# How the same story is drawn. steps: how many passes each picture gets. only: draw just these scenes, for the slow setting.
DESIGNS = {
    "qwen-fast": dict(name="Qwen-Image, quick setting", about="20 billion parameters, the largest model that fits. 4 passes per picture.", steps=4, takes=2),
    "ming": dict(name="Ming-Image 0.2", about="6 billion parameters, with a much larger language model reading the scene descriptions. 12 passes per picture.", steps=12, takes=2),
    "qwen-full": dict(name="Qwen-Image, full quality", about="The same model as the quick setting, with 40 double passes per picture. Two scenes only, to see whether the wait is worth it.",
                      steps=40, takes=1, only=(5, 12)),
}

# shot: what is seen. Names in braces are looked up in the story's cast. root: the picture shows the tulip root. need: what the checker looks for. label/chart: drawn by our own code.
SCENES = [
    dict(line="In the winter of 1637, a single flower bulb could cost more than a house.", label="HOLLAND, 1637", root=True,
         shot="On a snowy Dutch street at dusk, {merchant} stands on the left with a wide open amazed mouth, looking at the {root}, which rests on a red velvet cushion on a carved wooden table on the right. Behind them rises a grand brick canal house with glowing windows, a frozen canal and bare trees.",
         need="one bearded stick figure merchant in a feathered black hat with an amazed open mouth; one brown onion-like plant bulb on a red cushion; a brick canal house and snow"),
    dict(line="The Dutch were among the richest people in Europe, and they wanted something to show for it.",
         shot="A busy harbour on a bright morning. {merchant}, {weaver} and {widow} stroll along the quay side by side with proud smiles. An open wooden chest full of gold coins stands on the quay in front of them, between barrels, ropes and bales of cloth. Tall wooden sailing ships and warehouses fill the background.",
         need="a bearded merchant, a weaver in a grey cap and a woman in a blue dress, each with a visible mouth; wooden sailing ships; a chest of gold coins"),
    dict(line="Then came the tulip, with petals striped like flames.", label="SEMPER AUGUSTUS",
         shot="A walled Dutch garden in spring. One enormous white tulip with red flame-like stripes stands in the middle, twice as tall as the characters. {merchant} on the left and {innkeeper} on the right look up at it with wide open smiles. Clipped hedges, a brick path, flower beds and a church tower behind.",
         need="one giant tulip with red and white stripes; a bearded merchant and a bald innkeeper with a grey beard with visible open mouths; a garden"),
    dict(line="Nobody knew it yet, but those beautiful stripes came from a virus.",
         shot="A dim study with bookshelves, jars and one candle. On the wooden desk a wilting tulip with red and white striped petals droops over the edge of a clay pot. {merchant} leans over the desk from the right with a worried frown and studies the flower through a round magnifying glass, holding its wooden handle in one hand.",
         need="a drooping striped tulip in a clay pot; one bearded stick figure merchant in a feathered black hat with a visible worried mouth, holding a magnifying glass by its handle"),
    dict(line="In winter the bulbs were still in the ground, so people sat in taverns and traded promises on paper.",
         shot="A crowded warm tavern with low beams, a fireplace, barrels and hanging lanterns. {merchant}, {weaver} and {innkeeper} sit behind a long wooden table, facing us and laughing with open mouths. The merchant in the middle holds up one sheet of blank paper with both hands. Three pewter mugs, an inkwell and a pile of blank papers stand on the table.",
         need="a bearded merchant, a weaver in a grey cap and a bald innkeeper with visible open mouths behind a table; the merchant holds a sheet of paper; mugs standing on the table"),
    dict(line="The same bulb could be sold again and again, without anyone ever seeing it.", root=True,
         shot="A cutaway view of a winter garden. In the top half, {weaver}, {merchant} and {widow} stand in a row in the snow with sly smiles, and {merchant} in the middle hands one sheet of blank paper to {widow}. In the bottom half is a cross-section of dark soil with stones, worms and thin roots, where the {root} lies buried in the middle.",
         need="a weaver in a grey cap, a bearded merchant and a woman in a blue dress standing in snow with visible mouths; a sheet of paper; one brown onion-like plant bulb buried in the soil below"),
    dict(line="Prices climbed, and then they climbed faster.", chart=True,
         shot="Inside a trading hall with tall windows and wooden panels. A very large blank sheet of parchment in a wooden frame fills the whole left half of the wall. On the right half stand {merchant}, {widow} and {innkeeper}, looking at the parchment with wide open excited mouths, and {merchant} points at it with one arm.",
         need="a large blank framed sheet on the left; a bearded merchant, a woman in a blue dress and a bald innkeeper on the right with visible open mouths"),
    dict(line="Then, one day in February, a seller in Haarlem asked for bids, and nobody said a word.", label="HAARLEM, FEBRUARY 1637", root=True,
         shot="An auction room in cold daylight with leaded windows and wooden panels. On the right {merchant} stands behind a tall wooden desk with a nervous frown. The {root} lies on a pewter plate on the desk. On the left {weaver}, {innkeeper} and {widow} sit on a wooden bench with tightly closed, unhappy mouths and look away.",
         need="a bearded merchant behind a desk with a nervous mouth; one brown onion-like plant bulb on a plate; a weaver, a bald innkeeper and a woman in a blue dress on a bench with visible closed mouths"),
    dict(line="Within days, the buyers were gone.", root=True,
         shot="The same tavern, empty in grey morning light, with overturned wooden chairs, a cold fireplace and blank papers scattered on the floor. {merchant} sits alone at a table with a very sad frown and both hands resting on the table. The {root} lies on the table in front of them.",
         need="exactly one bearded stick figure merchant in a feathered black hat with a visible sad mouth; one brown onion-like plant bulb on the table; overturned chairs"),
    dict(line="And everyone was left with the same question. What is a flower really worth?",
         shot="A snowy hill at sunset above a wide Dutch landscape with windmills, frozen canals and a distant town. {merchant} stands on the hill with a small thoughtful smile and holds the green stem of one red and white striped tulip in one hand.",
         need="exactly one bearded stick figure merchant in a feathered black hat with a visible mouth, holding one striped tulip by its stem; windmills"),
    # Second story. It has pictures and labels only, no narration yet.
    dict(story="crash", line="In 1929, it felt like everyone in New York was getting rich, and everyone had a stock tip.", label="NEW YORK, 1929",
         shot="A sunny street corner in front of a grand stone bank with columns. {speculator} sits on a wooden shoeshine chair with a surprised open mouth. {shoeshine boy} kneels in front with a brush in one hand, looks up at them and talks with a big excited open mouth. Motor cars and people in hats pass behind.",
         need="a stick figure man in a light pinstripe suit on a chair with a surprised mouth; a stick figure boy in a newsboy cap holding a brush, with an open mouth; a stone bank and 1920s cars"),
    dict(story="crash", line="Then, one Thursday in October, the prices began to fall, and they did not stop.", label="BLACK THURSDAY",
         shot="The huge marble trading floor of the stock exchange with tall windows, crowded with worried traders in dark suits in the background. In front, {broker} on the left holds a long strip of ticker tape in both hands and stares at it with a shocked open mouth. {secretary} on the right covers both cheeks with her hands and has a frightened open mouth. Paper covers the floor.",
         need="a stick figure broker in a dark three-piece suit holding a paper strip with a shocked mouth; a stick figure woman with a short dark bob and a green hat, with a frightened mouth; a grand trading floor with paper on the floor"),
    dict(story="crash", line="The bankers sent a man onto the trading floor to buy steel shares, far above the market price.",
         shot="The same marble trading floor, seen from a low angle. {broker} strides through the middle with a calm confident smile and one arm raised high. Traders in dark suits on both sides step back and stare with open mouths. Light falls through the tall windows.",
         need="a stick figure broker in a dark three-piece suit in the middle with one arm raised and a calm smile; a crowd of traders with visible mouths; a grand hall"),
    dict(story="crash", line="It worked for a few days. Then came Tuesday, and sixteen million shares were sold.", label="BLACK TUESDAY",
         shot="A telephone room at night. {secretary} sits at a wooden desk between tall piles of paper, with a tired frown, and holds a black telephone earpiece to one ear. A candlestick telephone, a brass desk lamp and a glass-domed ticker machine stand on the desk, with paper tape spilling onto the floor.",
         need="a stick figure woman with a short dark bob and a green dress at a desk, with a tired mouth, holding an earpiece to one ear; a candlestick telephone, a brass lamp and piles of paper"),
    dict(story="crash", line="And a few people had bet that all of it would come crashing down.",
         shot="A luxurious wood-panelled office high above the city at dusk, with skyscrapers behind a tall window. {speculator} sits alone in a large leather armchair with a small satisfied smile, both hands resting on the arms of the chair. A desk with neat stacks of banknotes and a brass lamp stands beside them.",
         need="exactly one stick figure man with blond hair, glasses and a light pinstripe suit in an armchair with a small smile; stacks of banknotes; skyscrapers through a window"),
]
NARRATED = [s for s in SCENES if "story" not in s]
NARRATION = " ".join(s["line"] for s in NARRATED)
for scene in NARRATED:
    scene["story"] = "tulip"


def numbers(design):
    return DESIGNS[design].get("only", range(1, len(SCENES) + 1))


def scene_prompt(scene):
    """The scene comes first, then who is in it and what they wear, then the style."""
    story = STORIES[scene["story"]]
    shot = scene["shot"].format(root=ROOT + ", exactly like the object in Picture 2", **{who: "the " + who for who in story["cast"]})
    # Sentences may start with a character.
    shot = ". ".join(part[:1].upper() + part[1:] for part in shot.split(". "))
    looks = " ".join(f"The {who} has {look}." for who, look in story["cast"].items() if "{" + who + "}" in scene["shot"])
    return (f"A new scene with characters from Picture 1. {shot} {looks} They keep the hair, clothes and body they have in Picture 1. "
            f"Everyone in the picture is {FIGURE}. {LOOK} Setting: {story['setting']}")
