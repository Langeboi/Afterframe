"""Script, characters and scene prompts for the 1637 tulip test."""
STYLE = ("Hand-drawn 2D cartoon illustration, bold uneven black ink outlines, flat warm colours, light ink hatching, "
         "simple readable shapes, wide cinematic composition, 17th century Dutch setting. "
         "No text, no letters, no numbers, no speech bubbles, no watermark.")

DESIGNS = {
    "pompom": dict(name="Pom-pom heads", who="stick figure people with a perfectly round fluffy white wool pom-pom head, two black dot eyes, "
                   "tiny eyebrows, a small mouth, thin black stick arms and legs and simple 17th century Dutch clothes"),
    "cloud": dict(name="Cloud bodies", who="stick figure people whose head and body are one soft fluffy white cloud-shaped puff, with two black dot eyes, "
                  "tiny eyebrows, a small mouth, thin black stick arms and legs and a small 17th century Dutch hat"),
    "fuzzy": dict(name="Smooth heads, fuzzy hair", who="stick figure people with a smooth round white head, two black dot eyes, expressive eyebrows, "
                  "a huge fuzzy tuft of coloured hair, thin black stick arms and legs and fuzzy knitted 17th century Dutch clothes"),
}

SHEET = ("Character design sheet on a plain cream background: the same one of these {who}, shown three times side by side, "
         "full body, front view happy, three-quarter view worried, side view walking. ")

# label: text drawn by our own code, never by the image model.
SCENES = [
    dict(line="In the winter of 1637, a single flower bulb could cost more than a house.",
         label="HOLLAND, 1637", shot="A lone character stares in shock at one small brown flower bulb glowing on a velvet cushion, a tall brick canal house behind it, falling snow."),
    dict(line="The Dutch were among the richest people in Europe, and they wanted something to show for it.",
         shot="Rich merchants in black coats and big white collars strut proudly along a busy canal harbour full of sailing ships, barrels and chests of gold coins."),
    dict(line="Then came the tulip, with petals striped like flames.",
         label="SEMPER AUGUSTUS", shot="One giant white tulip with vivid flame-like red stripes stands in a walled garden, with tiny amazed characters gathered around looking up at it."),
    dict(line="Nobody knew it yet, but those beautiful stripes came from a virus.",
         shot="Close view of a red and white striped tulip leaning sickly in a pot, one curious character in a scholar's robe examines it through a big magnifying glass, dark moody room."),
    dict(line="In winter the bulbs were still in the ground, so people sat in taverns and traded promises on paper.",
         shot="Inside a crowded candlelit tavern, excited characters around a wooden table wave blank sheets of paper and raise beer mugs."),
    dict(line="The same bulb could be sold again and again, without anyone ever seeing it.",
         shot="A long line of characters outdoors in the snow pass one blank sheet of paper from hand to hand, while a single bulb sleeps underground in a cutaway of the soil below them."),
    dict(line="Prices climbed, and then they climbed faster.",
         chart=True, shot="A crowd of thrilled characters on the right side point upwards with wide eyes at an empty pale wall on the left side, coins flying in the air."),
    dict(line="Then, one day in February, a seller in Haarlem asked for bids, and nobody said a word.",
         label="HAARLEM, FEBRUARY 1637", shot="A nervous auctioneer behind a wooden desk holds up one bulb, facing rows of silent characters who look away awkwardly, dim cold light."),
    dict(line="Within days, the buyers were gone.",
         shot="An empty tavern at dawn with overturned chairs and blank papers scattered on the floor, one sad character sits alone holding a bulb."),
    dict(line="And everyone was left with the same question. What is a flower really worth?",
         shot="A single small character stands on a snowy hill at sunset holding one striped tulip and looking at it thoughtfully, windmills on the horizon."),
]
NARRATION = " ".join(s["line"] for s in SCENES)

def sheet_prompt(design):
    return SHEET.format(who=DESIGNS[design]["who"]) + STYLE

def scene_prompt(design, scene, reference=True):
    cast = "All characters are " + DESIGNS[design]["who"]
    if reference:
        cast += ", drawn exactly like the character in the reference image, in the same art style"
    return f"{scene['shot']} {cast}. {STYLE}"
