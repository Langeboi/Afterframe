"""Ready examples. Table Nine is the test story for realistic faces: each character returns in different places, sizes and angles."""

TABLE_NINE = dict(
    kind="drama", title="Table Nine",
    topic="A stranger books a table for two every Thursday and always eats alone. The woman who owns the restaurant falls for him, then learns who paid for the table.",
    narrator="Clara",
    world="A rainy northern harbour town today, in October. Brick warehouses, wet cobbles, fishing boats, warm lamps behind steamed windows.",
    cast=[
        ("person", "Clara", "a navy linen apron over a cream shirt with rolled sleeves",
         "a woman of 34 with dark brown curly hair pinned up loosely, green eyes, a straight nose, light freckles, full eyebrows and faint shadows under the eyes",
         "A woman of thirty-four with a warm, low, slightly tired voice and a light British accent. Intimate, as if telling a secret to a friend, with dry humour."),
        ("person", "Jonas", "a grey wool coat over a dark blue jumper",
         "a man of 37 with short sandy hair, blue-grey eyes, light stubble, a strong jaw, a slightly crooked nose",
         "A man in his late thirties with a quiet, deep, careful voice and a soft Northern European accent. Gentle and a little sad.",
         "a pale scar that cuts through the left eyebrow"),
        ("person", "Edie", "a red raincoat over a black top, and three silver rings",
         "a woman of 29 with straight shoulder-length copper hair and a fringe, pale skin, brown eyes, a round face, a small mouth and a wide gap between the eyebrows",
         "A woman in her late twenties with a bright, quick, slightly husky voice and a British accent. Restless and playful."),
        ("person", "Daniel", "a charcoal suit, a white shirt and no tie",
         "a man of 38 with neat black hair combed back, brown skin, dark eyes, high cheekbones, a clean-shaven narrow face and thick straight eyebrows",
         "A man of thirty-eight with a smooth, confident baritone voice and a clear British accent. Polite, controlled, a little too friendly."),
        ("person", "Ingrid", "a long camel wool coat with a cream scarf",
         "a woman of 68 with a silver chin-length bob, pale blue eyes, deep smile lines, thin lips, a long elegant nose and an upright posture",
         "A woman in her late sixties with a clear, dignified, slightly brittle voice and a soft Scandinavian accent. Slow and precise."),
        ("place", "the restaurant", "a small old harbour restaurant: dark green panelled walls, worn oak tables, brass wall lamps, white candles, one tall window to the street on the left, a kitchen hatch in the back wall", ""),
        ("place", "the harbour street", "a narrow cobbled harbour street at dusk in the rain: a small brick restaurant with a green door and glowing windows, one iron street lamp, moored fishing boats behind", ""),
    ],
    # A line with an empty description is told over the picture above it. The fourth value is where the camera looks.
    scenes=[
        ("Table nine", "", "My father left me a restaurant, a stack of unpaid bills, and a man I had never met.", "",
         "Wide shot of the harbour street at dusk in heavy rain. On the left, fishing boats rock in the dark water. In the middle, the small brick restaurant with warm light falling from its window on the wet cobbles. "
         "On the right, under the iron street lamp, a figure in a long camel coat stands with the back to us and watches the restaurant.", ["the harbour street"]),
        ("Table nine", "", "It was October. It had rained for nine days, and nobody was hungry.", "left", "", []),
        ("Table nine", "", "I didn't notice, then, that somebody was always standing under the lamp.", "right", "", []),

        ("Table nine", "", "He came on a Thursday, at seven exactly.", "",
         "Medium two-shot inside the restaurant, seen from the side. On the left, Jonas has just come in and stands in the open door, wet from the rain, arms relaxed at his sides, looking at Clara with a polite, uncertain half smile. "
         "On the right, Clara has stopped beside an empty oak table, turned towards Jonas, one hand resting flat on the table top, looking straight back at Jonas with raised eyebrows. "
         "Between them, a single lit candle on the table. Both faces are large, in three-quarter view. Rain and the blue street behind the open door.", ["Clara", "Jonas", "the restaurant"]),
        ("Table nine", "Jonas", "Table nine. It should be booked for two.", "Jonas", "", []),
        ("Table nine", "Clara", "Nobody asks for table nine. It wobbles, and it faces the kitchen.", "Clara", "", []),
        ("Table nine", "Jonas", "Then it's the right one.", "Jonas", "", []),

        ("Table nine", "", "He ordered one soup and two glasses of wine. He only touched one.", "middle",
         "Medium two-shot at a small corner table in the restaurant. On the left, Jonas sits without the coat, forearms resting on the table, looking up at Clara with a tired smile. "
         "On the right, Clara stands close to the table with both hands in the apron pocket, head tilted, looking down into the eyes of Jonas. In the middle, between them, two glasses of red wine in the candlelight: one is full, one is almost empty. "
         "An empty chair stands opposite Jonas. Both faces are large and warmly lit.", ["Clara", "Jonas", "the restaurant"]),
        ("Table nine", "Clara", "Will the other person be long?", "Clara", "", []),
        ("Table nine", "Jonas", "I'm starting to think so.", "Jonas", "", []),
        ("Table nine", "", "He said it kindly, the way you speak of weather.", "", "", []),

        ("The kitchen", "Edie", "He's been stood up. That's the saddest thing I've ever seen.", "Edie",
         "Medium two-shot in the restaurant beside the kitchen hatch. On the left, Edie leans with folded arms against the green wall, wet red raincoat, eyes wide with pity, whispering to Clara and looking at Clara. "
         "On the right, Clara stands very close, turned to Edie, biting back a smile, looking at Edie from the corner of the eyes. Between and behind them, far away and out of focus, a man sits alone at a candlelit table.", ["Clara", "Edie", "the restaurant"]),
        ("The kitchen", "Clara", "It's the fifth Thursday, Edie.", "Clara", "", []),
        ("The kitchen", "", "My sister laughed. A little too late, I thought afterwards.", "middle", "", []),

        ("The bill", "", "At ten he thanked me and left. I went to get his bill, and there wasn't one.", "",
         "Medium shot of Clara behind the counter of the empty restaurant at night, both hands flat on the wood, face lit from below by the cold light of the till, frowning down at it with parted lips. "
         "On the left, the corner table with two empty glasses, a candle that has just gone out and a thin thread of smoke. On the right, the dark window with rain running down.", ["Clara", "the restaurant"]),
        ("The bill", "", "Table nine had been paid for. Every Thursday, until Christmas.", "Clara", "", []),
        ("The bill", "", "Not by him.", "left", "", []),

        ("The offer", "Daniel", "You could be free of this place by Friday.", "Daniel",
         "Medium two-shot at a table in the restaurant in grey morning light. On the left, Daniel sits leaning forward with folded hands, smiling calmly and looking straight at Clara. "
         "On the right, Clara sits upright with crossed arms, turned towards Daniel, meeting the eyes of Daniel with distrust. In the middle, on the table between them, lies one unopened white envelope. Both faces are large.", ["Clara", "Daniel", "the restaurant"]),
        ("The offer", "", "Daniel knew what the building was worth before I had opened the envelope.", "middle", "", []),
        ("The offer", "Clara", "Who told you I was selling?", "Clara", "", []),

        ("The offer", "", "He didn't answer. That night I saw who had.", "",
         "Medium two-shot in the harbour street at night in the rain. Edie and Daniel stand face to face, close together under the iron street lamp. On the left, Edie looks up at Daniel, frightened, arms wrapped around herself. "
         "On the right, Daniel bends his head towards Edie and looks down into the eyes of Edie, serious. Behind them, the glowing restaurant window with the small dark shape of a woman who watches them.", ["Edie", "Daniel", "the harbour street"]),
        ("The offer", "Edie", "She can't know it was me.", "Edie", "", []),
        ("The offer", "", "On the twelfth Thursday, someone finally came for the second chair.", "left", "", []),

        ("The second chair", "Ingrid", "I believe you have been keeping my seat.", "Ingrid",
         "Medium two-shot inside the restaurant at night. On the left, Ingrid stands upright in the open door in the camel coat, raindrops on the shoulders, calm, looking at Jonas. "
         "On the right, Jonas has risen from the corner table and stands behind it, turned to Ingrid, pale, staring at Ingrid. Between them, on the table, a lit candle, two full glasses of wine and the empty second chair.", ["Jonas", "Ingrid", "the restaurant"]),
        ("The second chair", "Jonas", "Mother.", "Jonas", "", []),
        ("The second chair", "", "And I understood who had been standing under the lamp.", "Ingrid", "", []),
    ])
SAMPLES = {"table-nine": TABLE_NINE}
