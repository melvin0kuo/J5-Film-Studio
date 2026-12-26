/* SPDX-License-Identifier: GPL-2.0-only
 * J5 adapter copyright (c) 2026 melvin0kuo. Uses HNGSeries M-Film.
 * J5 adaptation: camera-specific labels and host-side frame export.
 * See THIRD_PARTY.md and LICENSES/GPL-2.0.txt at repository root. */
/* Host-side adapter for the GPL-2.0 M-Film shelf renderer. Compile with the
 * pinned upstream checkout (see film_stage.py). No Canon executable is used
 * by the camera. Each pose is drawn into the original 720x480 canvas. */
#include "fos_shelf.c"
#include <stdio.h>
#include <stdlib.h>

void sim_fonts(void);
void sim_films(void);
static struct fos_film stocks[12];
static const struct fos_label labels[] = {
    {FOS_LABEL_STRIPES,0,{RAMP_GRAY,170},{RAMP_GRAY,42},{RAMP_METAL,225},{RAMP_GRAY,242},{RAMP_GRAY,242},"NIKON","ORIGINAL","J5","NEUTRAL"},
    {FOS_LABEL_CAP,0,{RAMP_GREEN,135},{RAMP_GREEN,60},{RAMP_GRAY,220},{RAMP_GRAY,244},{RAMP_GRAY,244},"J5 FILM STUDIO","FUJI","SOFT","COOL GREEN"},
    {FOS_LABEL_BAND,0,{RAMP_GRAY,34},{RAMP_RED,145},{RAMP_GRAY,220},{RAMP_GRAY,246},{RAMP_GRAY,240},"J5 FILM STUDIO","LEICA","VIVID","HIGH CONTRAST"},
    {FOS_LABEL_BAND,0,{RAMP_AMBER,186},{RAMP_RED,140},{RAMP_GRAY,30},{RAMP_GRAY,245},{RAMP_GRAY,28},"J5 FILM STUDIO","KODAK","WARM","GOLDEN TONES"}
};
static void catalogue(void)
{
    const char *names[]={"Original","Fuji Soft","Leica Vivid","Kodak Warm"};
    const char *brands[]={"NIKON","J5 FILM STUDIO","J5 FILM STUDIO","J5 FILM STUDIO"};
    const char *notes[]={"Neutral camera rendering","Soft contrast, cool greens","Vivid colour, deep shadows","Golden highlights, warm colour"};
    const char *keys[]={"cinestill800t","velvia50","trix400","hp5","portra400","gold200","acros100","ektar100"};
    for(int i=0;i<4;i++) {
        stocks[i]=fos_films[0]; stocks[i].key="j5custom"; stocks[i].label=&labels[i];
        stocks[i].name=names[i]; stocks[i].brand=brands[i]; stocks[i].desc=notes[i]; stocks[i].process="J5";
    }
    for(int i=0;i<8;i++) {
        int k=0;
        while(k<fos_nfilms && strcmp(fos_films[k].key,keys[i])) k++;
        if(k==fos_nfilms) {fprintf(stderr,"Missing stock %s\n",keys[i]); exit(1);}
        stocks[i+4]=fos_films[k];
    }
    fos_films=stocks; fos_nfilms=12;
}
static void draw_stage(int page,int phase)
{
    const int steps=8;
    const char *tabs[]={"CUSTOM","CLASSICS","ARCHIVE"};
    pos.x=(float)phase/steps; pos.v=0; nlist=4; drop.x=0;
    for(int i=0;i<4;i++) list[i]=page*4+i;
    ui_bg_restore(0,0,FOS_W,FOS_H);
    for(int i=0;i<3;i++) {
        int x=232+i*128;
        fos_text_c(cv,&fos_font_xs,x,TABS_Y,tabs[i],i==page?C_ACCENT:C_TEXT3,OPAQUE,64);
        if(i==page) fos_rrect(cv,x-8,TABS_Y+6,16,3,1,C_ACCENT,OPAQUE);
    }
    draw_canisters(0,1,0,0);
    for(int i=0;i<4;i++) fos_disc(cv,(342+i*12)*256,DOTS_Y*256,2*256,FC(RAMP_GRAY,60),OPAQUE);
    draw_dot_marker();
    int selected=(phase+4)/8;
    float frac=pos.x-selected;
    float a=clampf(1-absf(frac)*2.2f,0,1);
    int opacity=(int)(a*a*(3-2*a)*256);
    const struct fos_film *film=&stocks[page*4+selected];
    int x=360-(int)(frac*70);
    fos_text_c(cv,&fos_font_xs,x,BRAND_Y,film->brand,C_ACCENT,opacity,64);
    fos_text_c(cv,&fos_font_xl,x,NAME_Y,film->name,C_TEXT,opacity,0);
    fos_text_c(cv,&fos_font_sm,x,DESC_Y,film->desc,C_TEXT2,opacity,0);
    const struct hint hints[]={{"<>","Film"},{"^v","Shelf"},{"OK","Load"},{"MENU","Back"}};
    ui_hints(hints,4);
}
int main(int argc,char **argv)
{
    if(argc!=2) return 2;
    static uint8_t screen[FOS_W*FOS_H], bg[FOS_W*FOS_H];
    static struct fos_canvas canvas;
    fos_ui_init(); sim_fonts(); sim_films(); catalogue();
    cv=&canvas; ui_bg=bg; fos_canvas_init(cv,screen,FOS_W,FOS_W,FOS_H);
    stage_bg(0,FOS_H);
    char path[1024];
    snprintf(path,sizeof(path),"%s/stage.idx",argv[1]);
    FILE *f=fopen(path,"wb"); if(!f) return 1;
    if(fwrite(bg,1,sizeof(bg),f)!=sizeof(bg) || fclose(f)) return 1;
    snprintf(path,sizeof(path),"%s/palette.bin",argv[1]);
    f=fopen(path,"wb"); if(!f) return 1;
    if(fwrite(fos_pal,4,256,f)!=256 || fclose(f)) return 1;
    for(int p=0;p<3;p++) for(int i=0;i<25;i++) {
        draw_stage(p,i);
        snprintf(path,sizeof(path),"%s/%02d.idx",argv[1],p*25+i);
        f=fopen(path,"wb"); if(!f) return 1;
        if(fwrite(screen,1,sizeof(screen),f)!=sizeof(screen) || fclose(f)) return 1;
    }
    ui_cans_free();
    return 0;
}
