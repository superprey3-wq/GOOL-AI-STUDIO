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
            with Image.open(ref) as original:
                rw,rh=original.size
                cropped=original.convert("RGB").crop((0,0,rw,round(rh*0.55)))
                crop_path=Path(td)/f"{key}_portrait.png"
                cropped.save(crop_path)
            node(key,"LoadImage",image=c.upload(crop_path))
            node(key+"mask","LoadImage",image=c.upload(path))
            node(key+"region","ImageToMask",image=[key+"mask",0],channel="red")
            node(key+"adapter","IPAdapterAdvanced",model=model,ipadapter=["loader",1],image=[key,0],attn_mask=[key+"region",0],weight=0.8,weight_type="linear",combine_embeds="concat",start_at=0.0,end_at=1.0,embeds_scaling="V only")
            model=[key+"adapter",0]
        node("pos","CLIPTextEncode",clip=["ckpt",1],text="Wide cinematic environmental shot of an abandoned radio station at night, rusty steel entrance door, cracked concrete walls, forest fog, flashlight illumination, two anthropomorphic animal detectives investigating the entrance, left black panther in dark trench coat and black gloves reaching toward the rusty door, right shorter red panda wearing a black knitted beanie, burgundy scarf, olive jacket and black gloves watching the forest, natural compact proportions, separate silhouettes, stylized 3D animated mystery film")
        node("lefttext","CLIPTextEncode",clip=["ckpt",1],text="Tall upright bipedal anthropomorphic black panther detective, amber eyes, dark trench coat, tie, black gloves, three quarter front view, standing beside entrance")
        node("righttext","CLIPTextEncode",clip=["ckpt",1],text="Shorter upright bipedal anthropomorphic red panda detective, black knitted beanie, burgundy scarf, olive jacket, black gloves, three quarter front view, standing beside partner")
        node("leftcond","ConditioningSetMask",conditioning=["lefttext",0],mask=["kaneregion",0],strength=1.2,set_cond_area="mask bounds")
        node("rightcond","ConditioningSetMask",conditioning=["righttext",0],mask=["ellisregion",0],strength=1.2,set_cond_area="mask bounds")
        node("combined1","ConditioningCombine",conditioning_1=["pos",0],conditioning_2=["leftcond",0])
        node("combined2","ConditioningCombine",conditioning_1=["combined1",0],conditioning_2=["rightcond",0])
        node("neg","CLIPTextEncode",clip=["ckpt",1],text="human face, human hands, bare skin, extra heads, extra limbs, duplicate characters, collage, text, watermark, plain studio background, character reference sheet, elongated legs, quadruped, pet, back view, tiny animal, human silhouette")
        node("latent","EmptyLatentImage",width=w,height=h,batch_size=1)
        node("layout","KSampler",model=["ckpt",0],positive=["combined2",0],negative=["neg",0],latent_image=["latent",0],seed=604,steps=30,cfg=7.5,sampler_name="euler",scheduler="normal",denoise=1.0)
        node("layoutdecode","VAEDecode",samples=["layout",0],vae=["ckpt",2])
        node("layoutsave","SaveImage",images=["layoutdecode",0],filename_prefix="gool_layout")
        node("sample","KSampler",model=model,positive=["combined2",0],negative=["neg",0],latent_image=["layout",0],seed=605,steps=25,cfg=6.5,sampler_name="euler",scheduler="normal",denoise=0.65)
        node("decode","VAEDecode",samples=["sample",0],vae=["ckpt",2])
        node("save","SaveImage",images=["decode",0],filename_prefix="gool_ipadapter_test")
        dest=ROOT/"outputs"/"ipadapter_test"/(uuid.uuid4().hex+".png")
        print("Generating two-character test...",flush=True)
        try:
            outputs=c.wait(c.submit(wf),timeout_s=1800)
            for key, target in (("layoutsave",dest.with_name(dest.stem+"_layout.png")),("save",dest)):
                files=c.output_files({key:outputs[key]},IMAGE_EXT)
                print(c.download(files[0],target),flush=True)
        finally:
            c.free()

if __name__=="__main__":
    main()
