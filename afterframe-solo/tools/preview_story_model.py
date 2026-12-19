"""Render a contact sheet for a story model description, without the writer or narration.

    python tools/preview_story_model.py tools/story_models.json "stacked memory" out.jpg

Each row is one scene action, sampled at five points. The file may hold one
description or a mapping of named descriptions.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import pulse_gl  # noqa: E402
import pulse_models  # noqa: E402


def main(path,name,output):
    data=json.loads(Path(path).read_text())
    spec=pulse_models.validate(data[name] if name in data else data)
    from PIL import Image
    marks=(.05,.3,.5,.7,.95)
    rows=[]
    with pulse_gl.renderer(True,True) as stage:
        if stage is None:
            raise SystemExit("EGL is unavailable")
        for step in spec["scenes"]:
            draw=pulse_models.scene_function(spec,step["scene"])
            row=[]
            for u in marks:
                params=draw(stage.put,u*6,u)
                image=stage.capture(*params)
                tile=Image.new("RGBA",image.size,"#0b1626")
                tile.alpha_composite(image)
                row.append(tile.convert("RGB").resize((432,330)))
            rows.append(row)
    sheet=Image.new("RGB",(432*len(marks),330*len(rows)),"#0b1626")
    for r,row in enumerate(rows):
        for c,tile in enumerate(row):
            sheet.paste(tile,(432*c,330*r))
    sheet.save(output,quality=88)
    print(json.dumps(spec["scenes"]))


if __name__=="__main__":
    main(*sys.argv[1:4])
