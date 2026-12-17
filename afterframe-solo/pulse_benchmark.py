"""Time the same script and drawings on two hosts. Never enqueue it for upload."""
import json
import os
from pathlib import Path
import tempfile
import time

import pulse_video
import resources

beats=[dict(line=line,art=art,kicker=k,label=l,publishers=['AFTERFRAME LAB']) for l,k,art,line in [
("2060 vs 3080","Two PCs, one Short","gpu","Which of these two PCs would you pick to make a daily tech video? The answer depends on the stage."),
("6 GB → 10 GB","Graphics memory","vram","The RTX 2060 has six gigabytes of video memory. This RTX 3080 has ten."),
("Room to fit","Local AI","stack","Those four extra gigabytes can let a larger language model fit on the graphics card, with less work sent back to the processor."),
("Same voice","Kokoro narration","microphone","But listen to this voice. It's running on a CPU. A faster graphics card won't make the same voice sound more natural."),
("12 vs 8 cores","The CPU trade-off","chip","The twelve core Ryzen in the first machine can actually help with narration and graphics, compared with the eight core chip in the second."),
("Time each step","The test","clock","For a fair comparison, run the same story on both systems. Time the script, the voice and the render separately.")]]


beats[-1]["steps"]=["script","voice","render"]

if __name__=="__main__":
    profile=resources.configure()
    cache=Path(os.getenv("HF_HOME","/models"))/"pulse"
    result={"gpu":profile["gpu_name"],"encoder":profile["encoder"],"threads":profile["threads"]}
    # Exclude first-use downloads. Rendering includes the drawing and encoding stages.
    for name in pulse_video.ASSETS:
        pulse_video.asset(cache,name)
    started=time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        duration,_=pulse_video.render(Path(tmp),beats,dict(voice=pulse_video.DEFAULT_VOICE,music=True,brand="Afterframe Pulse"),
                                      cache,timings=result)
    result.update(total_seconds=round(time.monotonic()-started,2),video_seconds=round(duration,2))
    print(json.dumps(result,indent=2))
