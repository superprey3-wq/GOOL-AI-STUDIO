"""Experimental two-character SDXL IPAdapter smoke test."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.backend.pipeline.comfy_client import ComfyClient, IMAGE_EXT
from PIL import Image
import tempfile
import uuid

def main():
    c=ComfyClient()
    c.free()
    w,h=576,1024
    wf={}
    def node(k,t,**inputs):
        wf[k]={"class_type":t,"inputs":inputs}
    node("ckpt","CheckpointLoaderSimple",ckpt_name="sd_xl_base_1.0.safetensors")
    node("loader","IPAdapterUnifiedLoader",model=["ckpt",0],preset="PLUS (high strength)")
    model=["loader",0]
    with tempfile.TemporaryDirectory() as td:
        for i,key in enumerate(("kane","ellis")):
            ref=ROOT/"assets"/"characters"/key/"approved.png"
            mask=Image.new("RGB",(w,h),"black")
            mask.paste("white",(i*w//2,0,(i+1)*w//2,h))
            path=Path(td)/f"{key}.png"
            mask.save(path)
            node(key,"LoadImage",image=c.upload(ref))
            node(key+"mask","LoadImage",image=c.upload(path))
            node(key+"region","ImageToMask",image=[key+"mask",0],channel="red")
            node(key+"adapter","IPAdapterAdvanced",model=model,ipadapter=["loader",1],image=[key,0],attn_mask=[key+"region",0],weight=0.85,weight_type="linear",combine_embeds="concat",start_at=0.0,end_at=1.0,embeds_scaling="V only")
            model=[key+"adapter",0]
        node("pos","CLIPTextEncode",clip=["ckpt",1],text="Cinematic stylized 3D animated detective film, exactly two anthropomorphic animals standing side by side outside an abandoned radio station, left black panther detective in dark trench coat and black gloves, right red panda detective in black beanie burgundy scarf olive jacket and black gloves, full body, separate silhouettes, fog, moody lighting, coherent animal anatomy")
        node("neg","CLIPTextEncode",clip=["ckpt",1],text="human face, human hands, bare skin, extra heads, extra limbs, duplicate characters, collage, text, watermark")
        node("latent","EmptyLatentImage",width=w,height=h,batch_size=1)
        node("sample","KSampler",model=model,positive=["pos",0],negative=["neg",0],latent_image=["latent",0],seed=601,steps=25,cfg=6.0,sampler_name="euler",scheduler="normal",denoise=1.0)
        node("decode","VAEDecode",samples=["sample",0],vae=["ckpt",2])
        node("save","SaveImage",images=["decode",0],filename_prefix="gool_ipadapter_test")
        dest=ROOT/"outputs"/"ipadapter_test"/(uuid.uuid4().hex+".png")
        print("Generating two-character test...",flush=True)
        try:
            print(c.run(wf,dest,IMAGE_EXT,timeout_s=1800),flush=True)
        finally:
            c.free()

if __name__=="__main__":
    main()
