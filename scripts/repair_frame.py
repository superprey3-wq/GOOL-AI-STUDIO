"""Masked SDXL repair, preserving pixels outside the selected region."""
import argparse
import sys
import tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from PIL import Image, ImageDraw, ImageFilter
from app.backend.pipeline.comfy_client import ComfyClient, IMAGE_EXT

def repair(source, dest, prompt, region, character=None):
    c=ComfyClient()
    with tempfile.TemporaryDirectory() as td:
        original=Image.open(source).convert("RGB")
        w,h=original.size
        mask=Image.new("L",(w,h),0)
        x,y,x2,y2=region
        ImageDraw.Draw(mask).rectangle((int(x*w),int(y*h),int(x2*w)-1,int(y2*h)-1),fill=255)
        mp=Path(td)/"mask.png"
        mask.convert("RGB").save(mp)
        wf={}
        def n(k,t,**inputs): wf[k]={"class_type":t,"inputs":inputs}
        n("ck","CheckpointLoaderSimple",ckpt_name="sd_xl_base_1.0.safetensors")
        n("src","LoadImage",image=c.upload(source))
        n("mask","LoadImage",image=c.upload(mp))
        n("m","ImageToMask",image=["mask",0],channel="red")
        n("enc","VAEEncode",pixels=["src",0],vae=["ck",2])
        n("noise","SetLatentNoiseMask",samples=["enc",0],mask=["m",0])
        model=["ck",0]
        if character:
            from gool.reference_library import reference_path
            ref=reference_path(character)
            if not ref.is_file():
                raise ValueError("Approved character reference is missing")
            n("ref","LoadImage",image=c.upload(ref))
            n("loader","IPAdapterUnifiedLoader",model=model,preset="PLUS (high strength)")
            n("adapter","IPAdapterAdvanced",model=["loader",0],ipadapter=["loader",1],image=["ref",0],attn_mask=["m",0],weight=0.85,weight_type="linear",combine_embeds="concat",start_at=0.0,end_at=1.0,embeds_scaling="V only")
            model=["adapter",0]
        n("pos","CLIPTextEncode",clip=["ck",1],text=prompt+", cinematic stylized 3D animation")
        n("neg","CLIPTextEncode",clip=["ck",1],text="human hands, extra limbs, duplicate heads, collage, malformed anatomy")
        n("sample","KSampler",model=model,positive=["pos",0],negative=["neg",0],latent_image=["noise",0],seed=__import__("secrets").randbelow(2**32),steps=25,cfg=6.5,sampler_name="euler",scheduler="normal",denoise=0.7)
        n("decode","VAEDecode",samples=["sample",0],vae=["ck",2])
        n("save","SaveImage",images=["decode",0],filename_prefix="gool_repair")
        tmp=Path(td)/"result.png"
        try:
            c.run(wf,tmp,IMAGE_EXT,timeout_s=1800)
            with Image.open(tmp) as generated:
                patch=generated.convert("RGB").resize(original.size)
                feather=mask.filter(ImageFilter.GaussianBlur(5))
                from PIL import ImageChops
                feather=ImageChops.multiply(feather,mask)
                Image.composite(patch,original,feather).save(dest)
        finally:
            c.free()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path);p.add_argument("dest",type=Path)
    p.add_argument("--prompt",required=True);p.add_argument("--region",nargs=4,type=float,required=True)
    p.add_argument("--character")
    a=p.parse_args()
    repair(a.source,a.dest,a.prompt,a.region,a.character)
