"""Experimental two-character SDXL IPAdapter smoke test."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.backend.pipeline.comfy_client import ComfyClient, IMAGE_EXT
from PIL import Image, ImageDraw, ImageFilter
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
    models={}
    with tempfile.TemporaryDirectory() as td:
        for i,key in enumerate(("kane","ellis")):
            ref=ROOT/"assets"/"characters"/key/"approved.png"
            mask=Image.new("RGB",(w,h),"black")
            mask.paste("white",((25 if i==0 else 300),(185 if i==0 else 290),(285 if i==0 else 555),925))
            mask=mask.filter(ImageFilter.GaussianBlur(12))
            path=Path(td)/f"{key}.png"
            mask.save(path)
            with Image.open(ref) as original:
                rw,rh=original.size
                cropped=original.convert("RGB").crop((0,0,rw,round(rh*0.8)))
                crop_path=Path(td)/f"{key}_portrait.png"
                cropped.save(crop_path)
            node(key,"LoadImage",image=c.upload(crop_path))
            node(key+"mask","LoadImage",image=c.upload(path))
            node(key+"region","ImageToMask",image=[key+"mask",0],channel="red")
            node(key+"adapter","IPAdapterAdvanced",model=["loader",0],ipadapter=["loader",1],image=[key,0],attn_mask=[key+"region",0],weight=0.85,weight_type="linear",combine_embeds="concat",start_at=0.1,end_at=0.9,embeds_scaling="V only")
            models[key]=[key+"adapter",0]
        node("pos","CLIPTextEncode",clip=["ckpt",1],text="Wide cinematic environmental shot of an abandoned radio station at night, rusty steel entrance door, cracked concrete walls, forest fog, soft cool frontal fill light, clearly visible faces and clothing, balanced exposure, flashlight illumination, two anthropomorphic animal detectives investigating the entrance, left black panther with entirely black fur and amber eyes, black trench coat, black tie, black gloves, no hat, right shorter red panda wearing a black knitted beanie, burgundy scarf, olive jacket and black gloves watching the forest, natural compact proportions, separate silhouettes, stylized 3D animated mystery film")
        node("neg","CLIPTextEncode",clip=["ckpt",1],text="human face, human hands, bare skin, extra heads, extra limbs, duplicate characters, collage, text, watermark, plain studio background, character reference sheet, elongated legs, quadruped, pet, back view, tiny animal, human silhouette, underexposed faces, red coat on panther")
        pose=Image.new("RGB",(w,h),"black")
        draw=ImageDraw.Draw(pose)
        colors=["#ff0000","#ff5500","#ffaa00","#ffff00","#aaff00","#55ff00","#00ff00","#00ff55","#00ffaa","#00ffff","#00aaff","#0055ff","#0000ff","#5500ff","#aa00ff","#ff00ff","#ff00aa"]
        edges=[(1,2),(1,5),(2,3),(3,4),(5,6),(6,7),(1,8),(8,9),(9,10),(1,11),(11,12),(12,13),(1,0),(0,14),(14,16),(0,15),(15,17)]
        for x,y,k in ((155,300,1.0),(425,410,0.82)):
            offsets=[(0,0),(0,75),(-58,85),(-80,185),(-95,270),(58,85),(82,180),(95,265),(-35,300),(-38,435),(-42,590),(35,300),(38,435),(42,590),(-15,-12),(15,-12),(-35,0),(35,0)]
            pts=[(round(x+dx*k),round(y+dy*k)) for dx,dy in offsets]
            for j,(u,v) in enumerate(edges):
                draw.line([pts[u],pts[v]],fill=colors[j],width=9)
            for j,(px,py) in enumerate(pts):
                draw.ellipse((px-5,py-5,px+5,py+5),fill=colors[j%len(colors)])
        posepath=Path(td)/"pose.png"
        pose.save(posepath)
        node("pose","LoadImage",image=c.upload(posepath))
        node("control","ControlNetLoader",control_net_name="xinsir_union_promax.safetensors")
        node("union","SetUnionControlNetType",control_net=["control",0],type="openpose")
        node("guided","ControlNetApplyAdvanced",positive=["pos",0],negative=["neg",0],control_net=["union",0],image=["pose",0],strength=0.85,start_percent=0.0,end_percent=0.85,vae=["ckpt",2])
        node("latent","EmptyLatentImage",width=w,height=h,batch_size=1)
        node("layout","KSampler",model=["ckpt",0],positive=["guided",0],negative=["guided",1],latent_image=["latent",0],seed=604,steps=30,cfg=7.5,sampler_name="euler",scheduler="normal",denoise=1.0)
        node("layoutdecode","VAEDecode",samples=["layout",0],vae=["ckpt",2])
        node("layoutsave","SaveImage",images=["layoutdecode",0],filename_prefix="gool_layout")
        previous=["layout",0]
        for j,(key,description) in enumerate((
            ("kane","black panther detective, entirely black feline fur, broad feline muzzle, amber eyes, no white markings, no hat, black trench coat, tie, black gloves"),
            ("ellis","red panda detective, orange red fur, white cheek markings, black knitted beanie, burgundy scarf, olive jacket, black gloves")
        )):
            node(key+"text","CLIPTextEncode",clip=["ckpt",1],text=description+", stylized cinematic 3D animation, soft frontal lighting")
            node(key+"negative","CLIPTextEncode",clip=["ckpt",1],text=("hat, cap, beanie, white muzzle, raccoon, red panda" if key=="kane" else "bare head, missing hat, black panther")+", extra limbs, human hands, duplicate character")
            node(key+"noise","SetLatentNoiseMask",samples=previous,mask=[key+"region",0])
            node(key+"refine","KSampler",model=models[key],positive=[key+"text",0],negative=[key+"negative",0],latent_image=[key+"noise",0],seed=605+j,steps=25,cfg=6.5,sampler_name="euler",scheduler="normal",denoise=0.7)
            previous=[key+"refine",0]
        node("decode","VAEDecode",samples=previous,vae=["ckpt",2])
        node("save","SaveImage",images=["decode",0],filename_prefix="gool_ipadapter_test")
        dest=ROOT/"outputs"/"ipadapter_test"/(uuid.uuid4().hex+".png")
        dest.parent.mkdir(parents=True,exist_ok=True)
        pose.save(dest.with_name(dest.stem+"_pose.png"))
        print("Generating ControlNet pose test...",flush=True)
        try:
            outputs=c.wait(c.submit(wf),timeout_s=1800)
            for key, target in (("layoutsave",dest.with_name(dest.stem+"_layout.png")),("save",dest)):
                files=c.output_files({key:outputs[key]},IMAGE_EXT)
                print(c.download(files[0],target),flush=True)
        finally:
            c.free()

if __name__=="__main__":
    main()
