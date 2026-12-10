"""WebGL 렌더러(외부 라이브러리 없음). 계산·저장 코드를 부르지 않고 계약 데이터(지오메트리·필드·시간)만 그린다."""

RENDERER_JS = r"""
(function(){
const M4={
 ident(){return new Float32Array([1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1])},
 mul(a,b){const o=new Float32Array(16);for(let c=0;c<4;c++)for(let r=0;r<4;r++){let s=0;for(let k=0;k<4;k++)s+=a[k*4+r]*b[c*4+k];o[c*4+r]=s}return o},
 persp(f,asp,n,fa){const t=1/Math.tan(f/2),o=new Float32Array(16);o[0]=t/asp;o[5]=t;o[10]=(fa+n)/(n-fa);o[11]=-1;o[14]=2*fa*n/(n-fa);return o},
 look(e,c,u){let z=norm(sub(e,c)),x=norm(cross(u,z)),y=cross(z,x);return new Float32Array([x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-dot(x,e),-dot(y,e),-dot(z,e),1])}
};
function sub(a,b){return[a[0]-b[0],a[1]-b[1],a[2]-b[2]]}function add(a,b){return[a[0]+b[0],a[1]+b[1],a[2]+b[2]]}
function mulv(a,s){return[a[0]*s,a[1]*s,a[2]*s]}function dot(a,b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]}
function cross(a,b){return[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]}
function len(a){return Math.hypot(a[0],a[1],a[2])}function norm(a){const l=len(a)||1;return[a[0]/l,a[1]/l,a[2]/l]}

const VS=`attribute vec3 a_pos;attribute vec3 a_nrm;attribute vec3 a_snrm;attribute vec4 a_misc;
uniform mat4 u_vp;uniform float u_pass;uniform float u_outline;uniform vec3 u_light;uniform float u_floor;uniform vec3 u_jit;
varying vec3 v_wp;varying vec3 v_n;varying vec4 v_misc;
void main(){vec3 p=a_pos;if(u_pass>1.5&&u_pass<2.5)p+=normalize(a_snrm)*u_outline;
 v_wp=p;v_n=a_nrm;v_misc=a_misc;
 if(u_pass>0.5&&u_pass<1.5){float t=(p.y-u_floor)/u_light.y;vec3 q=p-u_light*t+u_jit;q.y=u_floor+0.05;gl_Position=u_vp*vec4(q,1.0);return;}
 gl_Position=u_vp*vec4(p,1.0);}`;
const FS=`precision highp float;varying vec3 v_wp;varying vec3 v_n;varying vec4 v_misc;
uniform sampler2D u_cmap;uniform sampler2D u_fld;uniform float u_fmode;uniform vec4 u_fdom;uniform vec3 u_cam;uniform vec3 u_light;
uniform vec3 u_lbase;uniform vec4 u_look;uniform float u_dmode;uniform float u_exp;uniform vec3 u_ltint;
uniform vec4 u_clip;uniform float u_clipon;uniform float u_pass;uniform float u_selpart;uniform vec3 u_selcol;uniform float u_alpha;uniform vec3 u_ghost;uniform float u_floorPass;uniform vec3 u_target;
vec3 fieldColor(vec3 p){vec2 uv=p.xz*u_fdom.zw+u_fdom.xy;float v=texture2D(u_fld,clamp(uv,0.0,1.0)).r;return texture2D(u_cmap,vec2(clamp(v,0.0,1.0),0.5)).rgb;}
vec3 base(float m){if(m<0.5)return vec3(0.16,0.27,0.43);if(m<1.5)return vec3(0.36,0.40,0.46);if(m<2.5)return vec3(0.10,0.62,0.62);return vec3(0.6,0.6,0.62);}
vec3 shade(vec3 b,vec3 N,vec3 V,float metal,float rough){vec3 L=normalize(u_light);vec3 H=normalize(L+V);float nl=max(dot(N,L),0.0);
 float hemi=0.5+0.5*N.y;vec3 amb=mix(vec3(0.50,0.54,0.60),vec3(0.90,0.94,0.99),hemi)*0.58;
 float sp=pow(max(dot(N,H),0.0),mix(24.0,110.0,1.0-rough));vec3 R=reflect(-V,N);
 vec3 env=mix(vec3(0.28,0.31,0.36),vec3(0.95,0.98,1.0),smoothstep(-0.15,0.75,R.y))+0.18*smoothstep(0.0,0.06,abs(R.y))*0.0;
 float fr=pow(1.0-max(dot(N,V),0.0),4.0);
 vec3 diff=b*(amb+nl*vec3(1.0,0.97,0.92)*0.82);
 vec3 col=diff*(1.0-0.55*metal)+env*mix(vec3(0.05),b*1.25,metal)*(0.22+0.55*metal)*(0.55+fr)+sp*mix(vec3(0.30),b*1.6+0.2,metal)*(0.35+0.65*nl);
 return col;}
void main(){
 if(u_clipon>0.5&&dot(u_clip.xyz,v_wp)>u_clip.w)discard;
 if(u_pass>0.5&&u_pass<1.5){gl_FragColor=vec4(0.04,0.08,0.14,u_alpha);return;}
 if(u_pass>1.5&&u_pass<2.5){gl_FragColor=vec4(u_selcol,1.0);return;}
 if(u_pass>2.5&&u_pass<3.5){gl_FragColor=vec4(u_ghost,u_alpha);return;}
 if(u_pass>3.5){float d=length(v_wp.xz-u_target.xz);float fade=1.0-smoothstep(u_target.y*0.55,u_target.y*1.35,d);
  gl_FragColor=vec4(vec3(0.80,0.85,0.90),0.55*fade);return;}
 vec3 V=normalize(u_cam-v_wp);vec3 N=normalize(v_n);float m=v_misc.y;vec3 col;
 if(!gl_FrontFacing){
  vec3 d=normalize(v_wp-u_cam);float den=dot(u_clip.xyz,d);float t=(u_clip.w-dot(u_clip.xyz,u_cam))/(abs(den)<1e-6?1e-6:den);vec3 q=u_cam+d*t;
  vec3 c;if(u_fmode>0.5&&u_dmode>0.5&&m<0.5)c=fieldColor(q);else c=vec3(0.80,0.87,0.93);
  float h=step(0.5,fract((q.x+q.y+q.z)/6.0));c*=0.94+0.06*h;
  vec3 Nc=normalize(u_clip.xyz);float nl=max(dot(Nc,normalize(u_light)),0.0)*0.12+0.9;gl_FragColor=vec4(c*nl,1.0);return;}
 vec3 b=base(m);float metal=m<0.5?0.85:(m<1.5?0.6:0.15);float rough=m<0.5?0.32:0.45;
 if(m<0.5||(m>2.5&&u_look.w<0.5)){b=u_lbase;metal=u_look.x;rough=u_look.y;float pt=u_look.z;
  if(pt>0.5&&pt<1.5){float s=fract(sin(floor(v_wp.z*6.0)*12.9898)*43758.5453);b*=0.93+0.14*s;rough=clamp(rough+0.12*s,0.0,1.0);}
  else if(pt>1.5&&pt<2.5){b*=0.96+0.04*sin(length(v_wp.xz)*9.0);}
  else if(pt>2.5){float n=fract(sin(dot(floor(v_wp.xz*3.0),vec2(12.9898,78.233)))*43758.5453);b*=0.985+0.03*n;}}
 if(u_fmode>0.5&&u_dmode>0.5&&m<0.5){vec3 f=fieldColor(v_wp);if(u_dmode>1.5){b=mix(b,f,0.62);}else{b=f;metal=0.12;rough=0.6;}}
 col=shade(b,N,V,metal,rough)*u_ltint*u_exp;
 if(abs(v_misc.x-u_selpart)<0.5){float fr=pow(1.0-max(dot(N,V),0.0),2.0);col=mix(col,u_selcol,0.06+0.22*fr);}
 gl_FragColor=vec4(col,1.0);}`;

function ramp(stops){const o=new Uint8Array(256*4);for(let i=0;i<256;i++){const t=i/255;let k=0;while(k<stops.length-2&&t>stops[k+1][0])k++;const a=stops[k],b=stops[k+1],f=Math.min(1,Math.max(0,(t-a[0])/(b[0]-a[0])));for(let c=0;c<3;c++)o[i*4+c]=Math.round(255*(a[1][c]+(b[1][c]-a[1][c])*f));o[i*4+3]=255}return o}
const RAMPS={
 inferno:[[0,[0.09,0.17,0.43]],[0.25,[0.36,0.21,0.63]],[0.5,[0.78,0.27,0.46]],[0.75,[0.97,0.60,0.20]],[1,[0.99,0.93,0.55]]],
 viridis:[[0,[0.27,0.0,0.33]],[0.25,[0.23,0.32,0.55]],[0.5,[0.13,0.57,0.55]],[0.75,[0.37,0.79,0.38]],[1,[0.99,0.91,0.14]]]};
window.PhysRamps=RAMPS;window.PhysRampCss=function(n){const r=ramp(RAMPS[n]),s=[];for(let i=0;i<=8;i++){const k=Math.round(i*255/8)*4;s.push('rgb('+r[k]+','+r[k+1]+','+r[k+2]+') '+(i*12.5)+'%')}return'linear-gradient(to top,'+s.join(',')+')'};

class Mesh{ // 삼각형 수프: pos,nrm,snrm(부드러운 법선),misc(part,mat,0,0)
 constructor(){this.pos=[];this.nrm=[];this.snrm=[];this.misc=[];this.parts=[]}
 tri(p0,p1,p2,n,part,mat,sn){for(const p of[p0,p1,p2]){this.pos.push(p[0],p[1],p[2]);this.nrm.push(n[0],n[1],n[2]);const s=sn||n;this.snrm.push(s[0],s[1],s[2]);this.misc.push(part,mat,0,0)}}
 quad(a,b,c,d,n,part,mat){this.tri(a,b,c,n,part,mat);this.tri(a,c,d,n,part,mat)}
 box(x0,x1,y0,y1,z0,z1,part,mat){const P=(x,y,z)=>[x,y,z];
  this.quad(P(x0,y0,z1),P(x1,y0,z1),P(x1,y1,z1),P(x0,y1,z1),[0,0,1],part,mat);this.quad(P(x1,y0,z0),P(x0,y0,z0),P(x0,y1,z0),P(x1,y1,z0),[0,0,-1],part,mat);
  this.quad(P(x0,y1,z1),P(x1,y1,z1),P(x1,y1,z0),P(x0,y1,z0),[0,1,0],part,mat);this.quad(P(x0,y0,z0),P(x1,y0,z0),P(x1,y0,z1),P(x0,y0,z1),[0,-1,0],part,mat);
  this.quad(P(x1,y0,z1),P(x1,y0,z0),P(x1,y1,z0),P(x1,y1,z1),[1,0,0],part,mat);this.quad(P(x0,y0,z0),P(x0,y0,z1),P(x0,y1,z1),P(x0,y1,z0),[-1,0,0],part,mat)}
 finish(){ // 같은 위치 정점의 법선을 평균해 윤곽선용 부드러운 법선을 만든다
  const key=i=>Math.round(this.pos[3*i]*50)+','+Math.round(this.pos[3*i+1]*50)+','+Math.round(this.pos[3*i+2]*50)+','+this.misc[4*i];const acc=new Map(),n=this.pos.length/3;
  for(let i=0;i<n;i++){const k=key(i),a=acc.get(k)||[0,0,0];a[0]+=this.nrm[3*i];a[1]+=this.nrm[3*i+1];a[2]+=this.nrm[3*i+2];acc.set(k,a)}
  for(let i=0;i<n;i++){const a=acc.get(key(i)),l=Math.hypot(a[0],a[1],a[2])||1;this.snrm[3*i]=a[0]/l;this.snrm[3*i+1]=a[1]/l;this.snrm[3*i+2]=a[2]/l}
  this.edges=this.sharpEdges();return this}
 sharpEdges(){const n=this.pos.length/9,map=new Map(),out=[];const P=(t,k)=>[this.pos[9*t+3*k],this.pos[9*t+3*k+1],this.pos[9*t+3*k+2]];
  const key=p=>Math.round(p[0]*50)+','+Math.round(p[1]*50)+','+Math.round(p[2]*50);
  for(let t=0;t<n;t++){const a=P(t,0),b=P(t,1),c=P(t,2),fn=norm(cross(sub(b,a),sub(c,a)));const pid=this.misc[12*t];
   for(const[u,v]of[[a,b],[b,c],[c,a]]){const ku=key(u),kv=key(v),k=ku<kv?ku+'|'+kv+'|'+pid:kv+'|'+ku+'|'+pid;const e=map.get(k);if(e)e.n.push(fn);else map.set(k,{u,v,n:[fn],part:pid})}}
  for(const e of map.values()){if(e.n.length===1||dot(e.n[0],e.n[1])<0.82)out.push(...e.u,e.part,...e.v,e.part)}return new Float32Array(out)}
}
window.PhysMesh=Mesh;

class Viewer{
 constructor(canvas,opts){this.cv=canvas;this.o=Object.assign({},opts);const gl=canvas.getContext('webgl',{antialias:true,stencil:true,alpha:false,preserveDrawingBuffer:true});
  if(!gl){this.ok=false;return}this.ok=true;this.gl=gl;gl.getExtension('OES_standard_derivatives');
  this.prog=this.link(VS,FS);this.loc={};
  for(const n of['a_pos','a_nrm','a_snrm','a_misc'])this.loc[n]=gl.getAttribLocation(this.prog,n);
  this.U={};for(const n of['u_vp','u_pass','u_outline','u_light','u_floor','u_jit','u_cmap','u_fld','u_fmode','u_fdom','u_cam','u_clip','u_clipon','u_selpart','u_selcol','u_alpha','u_ghost','u_target','u_lbase','u_look','u_dmode','u_exp','u_ltint'])this.U[n]=gl.getUniformLocation(this.prog,n);
  this.cmapTex=gl.createTexture();this.fldTex=gl.createTexture();this.setRamp('viridis');this.setField(new Uint8Array([0]),1,1,false);
  this.meshes=[];this.ghost=null;this.cam={az:-0.62,el:0.42,dist:900,t:[200,0,0],fov:0.62};this.light=norm([-0.5,0.85,0.55]);
  this.look={base:[0.16,0.27,0.43],metal:0.85,rough:0.32,pattern:0,def:1};this.dmode=1;this.exposure=1;this.tint=[1,1,1];this.floorY=0;this.fmode=0;this.fdom=[0,0,1,1];this.clip={on:false,axis:0,pos:0,flip:false};this.selPart=-1;this.shadow=true;this.edges=true;this.hov=null;
  this.frames=0;this.dirty=true;this.ft=[];this.bind();this.loop()}
 link(vs,fs){const gl=this.gl,mk=(t,s)=>{const sh=gl.createShader(t);gl.shaderSource(sh,s);gl.compileShader(sh);if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw new Error(gl.getShaderInfoLog(sh));return sh};
  const p=gl.createProgram();gl.attachShader(p,mk(gl.VERTEX_SHADER,vs));gl.attachShader(p,mk(gl.FRAGMENT_SHADER,fs));gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw new Error(gl.getProgramInfoLog(p));return p}
 setRamp(n){const gl=this.gl;this.ramp=n;gl.bindTexture(gl.TEXTURE_2D,this.cmapTex);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,256,1,0,gl.RGBA,gl.UNSIGNED_BYTE,ramp(RAMPS[n]));
  for(const[k,v]of[[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],[gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]])gl.texParameteri(gl.TEXTURE_2D,k,v);this.dirty=true}
 setField(u8,w,h,on){const gl=this.gl;gl.bindTexture(gl.TEXTURE_2D,this.fldTex);gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);gl.texImage2D(gl.TEXTURE_2D,0,gl.LUMINANCE,w,h,0,gl.LUMINANCE,gl.UNSIGNED_BYTE,u8);
  for(const[k,v]of[[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],[gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]])gl.texParameteri(gl.TEXTURE_2D,k,v);this.fmode=on?1:0;this.dirty=true}
 upload(m){const gl=this.gl,mk=a=>{const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,a,gl.STATIC_DRAW);return b};
  return{n:m.pos.length/3,pos:mk(new Float32Array(m.pos)),nrm:mk(new Float32Array(m.nrm)),snrm:mk(new Float32Array(m.snrm)),misc:mk(new Float32Array(m.misc)),m,
   edge:m.edges.length?{n:m.edges.length/4,pos:mk(this.edgeArr(m.edges,0)),misc:mk(this.edgeArr(m.edges,1))}:null}}
 edgeArr(e,which){const n=e.length/8,o=[];for(let i=0;i<n;i++){const p=e.subarray(8*i,8*i+8);if(which===0)o.push(p[0],p[1],p[2],p[4],p[5],p[6]);else o.push(p[3],0,0,0,p[7],0,0,0)}return new Float32Array(o)}
 setMeshes(list){this.meshes=list.map(m=>this.upload(m));this.pickList=list;this.dirty=true}
 setLook(l){this.look={base:l.base,metal:l.metal,rough:l.rough,pattern:l.pattern,def:l.id==='default'?1:0};this.dirty=true}
 setLight(l){this.light=norm(l.dir);this.tint=l.tint;this.exposure=l.exposure;this.dirty=true}
 setDisplay(d){this.dmode=d==='real'?0:(d==='overlay'?2:1);this.dirty=true}
 setGhost(m,color,alpha){this.ghost=m?{g:this.upload(m),color,alpha}:null;this.dirty=true}
 resize(){const d=Math.min(devicePixelRatio||1,2),w=Math.max(2,Math.round(this.cv.clientWidth*d)),h=Math.max(2,Math.round(this.cv.clientHeight*d));if(this.cv.width!==w||this.cv.height!==h){this.cv.width=w;this.cv.height=h;this.dirty=true}}
 eye(){const c=this.cam;return[c.t[0]+c.dist*Math.cos(c.el)*Math.sin(c.az),c.t[1]+c.dist*Math.sin(c.el),c.t[2]+c.dist*Math.cos(c.el)*Math.cos(c.az)]}
 vp(){const asp=this.cv.width/this.cv.height,e=this.eye();this.view=M4.look(e,this.cam.t,[0,1,0]);this.proj=M4.persp(this.cam.fov,asp,this.cam.dist*0.02,this.cam.dist*12);return M4.mul(this.proj,this.view)}
 fit(bb){const c=[(bb[0]+bb[3])/2,(bb[1]+bb[4])/2,(bb[2]+bb[5])/2],r=len([bb[3]-bb[0],bb[4]-bb[1],bb[5]-bb[2]])/2;const asp=Math.max(0.3,this.cv.clientWidth/Math.max(1,this.cv.clientHeight)),fx=2*Math.atan(Math.tan(this.cam.fov/2)*asp),fm=Math.min(this.cam.fov,fx);this.cam.t=c;this.cam.dist=r/Math.sin(fm/2)*(asp>=1.4?0.72:0.95);this.bb=bb;this.floorY=bb[1]-Math.max(2,(bb[4]-bb[1])*0.02);const R=(this.inset&&this.inset.right)||0;if(R>0)this.fitInset(bb,R);this.dirty=true}
 /* inset.right(px): 오른쪽 R px는 화면 위에 띄우는 창 자리로 비워 두고, 모형을 나머지 폭 안에 맞춘다(기본 맞춤 전용. 사용자가 저장한 카메라는 건드리지 않는다). 값이 없으면 기존 맞춤과 같다. */
 fitInset(bb,R){const W0=this.cv.clientWidth,H0=Math.max(1,this.cv.clientHeight),asp=Math.max(0.3,W0/H0),mg=10,cam=this.cam,cs=[];for(let i=0;i<8;i++)cs.push([bb[i&1?3:0],bb[i&2?4:1],bb[i&4?5:2]]);
  const meas=()=>{const V=M4.look(this.eye(),cam.t,[0,1,0]),A=M4.mul(M4.persp(cam.fov,asp,cam.dist*0.02,cam.dist*12),V);let lo=1e9,hi=-1e9;for(const p of cs){const w=A[3]*p[0]+A[7]*p[1]+A[11]*p[2]+A[15];if(!(w>0))return null;const x=((A[0]*p[0]+A[4]*p[1]+A[8]*p[2]+A[12])/w+1)/2*W0;lo=Math.min(lo,x);hi=Math.max(hi,x)}return{lo,hi,r:[V[0],V[4],V[8]]}};
  const free=W0-R-2*mg;if(!(free>0))return;for(let k=0;k<3;k++){const q=meas();if(!q)return;cam.dist/=Math.min(1,free/Math.max(1,q.hi-q.lo));const q2=meas();if(!q2)return;const dx=(mg+free/2-(q2.lo+q2.hi)/2)*2*cam.dist*Math.tan(cam.fov/2)/H0;cam.t=[cam.t[0]-q2.r[0]*dx,cam.t[1]-q2.r[1]*dx,cam.t[2]-q2.r[2]*dx]}}
 preset(n){const P={front:[0,0.0],top:[0,1.5],side:[1.5708,0.0],iso:[-0.62,0.42],end:[1.5708,0.0]};const p=P[n]||P.iso;this.cam.az=p[0];this.cam.el=p[1];if(this.bb)this.fit(this.bb);this.dirty=true}
 clipPlane(){const c=this.clip,ax=[[1,0,0],[0,1,0],[0,0,1]][c.axis],s=c.flip?-1:1;return[ax[0]*s,ax[1]*s,ax[2]*s,c.pos*s]}
 draw(){if(!this.ok)return;const gl=this.gl;this.resize();gl.viewport(0,0,this.cv.width,this.cv.height);gl.clearColor(0.925,0.945,0.968,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT|gl.STENCIL_BUFFER_BIT);
  gl.useProgram(this.prog);const VP=this.vp(),e=this.eye(),U=this.U;gl.uniformMatrix4fv(U.u_vp,false,VP);gl.uniform3fv(U.u_cam,e);gl.uniform3fv(U.u_light,this.light);gl.uniform1f(U.u_floor,this.floorY);
  const cp=this.clipPlane();gl.uniform4fv(U.u_clip,cp);gl.uniform1f(U.u_clipon,this.clip.on?1:0);gl.uniform1f(U.u_fmode,this.fmode);gl.uniform4fv(U.u_fdom,this.fdom);
  gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,this.cmapTex);gl.uniform1i(U.u_cmap,0);gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,this.fldTex);gl.uniform1i(U.u_fld,1);
  gl.uniform3fv(U.u_lbase,this.look.base);gl.uniform4fv(U.u_look,[this.look.metal,this.look.rough,this.look.pattern,this.look.def]);gl.uniform1f(U.u_dmode,this.dmode);gl.uniform1f(U.u_exp,this.exposure);gl.uniform3fv(U.u_ltint,this.tint);gl.uniform1f(U.u_selpart,this.selPart);gl.uniform3fv(U.u_selcol,[1.0,0.55,0.1]);gl.uniform1f(U.u_alpha,1);
  gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.disable(gl.CULL_FACE);gl.disable(gl.BLEND);
  const bb=this.bb||[0,0,0,1,1,1],span=Math.max(bb[3]-bb[0],bb[5]-bb[2],bb[4]-bb[1]);
  // 바닥(옅은 원형 페이드)
  {const f=this.floorY,R=span*3,t=[(bb[0]+bb[3])/2,span*0.9,(bb[2]+bb[5])/2];const q=[t[0]-R,f,t[2]-R,t[0]+R,f,t[2]-R,t[0]+R,f,t[2]+R,t[0]-R,f,t[2]+R];
   const tri=new Float32Array([q[0],q[1],q[2],q[3],q[4],q[5],q[6],q[7],q[8],q[0],q[1],q[2],q[6],q[7],q[8],q[9],q[10],q[11]]);
   this.drawRaw(tri,4,{blend:true,target:t})}
  // 부드러운 그림자: 광원 방향 평면 투영 여러 번(스텐실로 한 번만 칠함)
  if(this.shadow){gl.enable(gl.STENCIL_TEST);gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);const J=[[0,0],[1,0],[-1,0],[0,1],[0,-1],[.7,.7],[-.7,.7],[.7,-.7],[-.7,-.7]];const sp=span*0.012;
   for(const j of J){gl.clear(gl.STENCIL_BUFFER_BIT);gl.stencilFunc(gl.EQUAL,0,255);gl.stencilOp(gl.KEEP,gl.KEEP,gl.INCR);gl.uniform1f(U.u_pass,1);gl.uniform3fv(U.u_jit,[j[0]*sp,0,j[1]*sp]);gl.uniform1f(U.u_alpha,0.075);
    for(const m of this.meshes)this.bindDraw(m,gl.TRIANGLES)}
   gl.disable(gl.STENCIL_TEST);gl.depthMask(true);gl.disable(gl.BLEND)}
  // 본체
  gl.uniform1f(U.u_pass,0);gl.uniform1f(U.u_alpha,1);for(const m of this.meshes)this.bindDraw(m,gl.TRIANGLES);
  // 선택 윤곽(뒤집힌 껍질)
  if(this.selPart>=0){gl.enable(gl.CULL_FACE);gl.cullFace(gl.FRONT);gl.uniform1f(U.u_pass,2);gl.uniform1f(U.u_outline,span*0.006);for(const m of this.meshes)this.bindDraw(m,gl.TRIANGLES,this.selPart);gl.disable(gl.CULL_FACE)}
  // 모서리선
  if(this.edges){gl.uniform1f(U.u_pass,3);gl.uniform3fv(U.u_ghost,[0.08,0.14,0.24]);gl.uniform1f(U.u_alpha,0.7);gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);for(const m of this.meshes)if(m.edge)this.bindEdges(m);gl.disable(gl.BLEND)}
  // 변형 전 유령(윤곽 + 옅은 면)
  if(this.ghost){const g=this.ghost;gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);gl.uniform1f(U.u_pass,3);gl.uniform3fv(U.u_ghost,g.color);gl.uniform1f(U.u_alpha,g.alpha);this.bindDraw(g.g,gl.TRIANGLES);gl.depthMask(true);
   gl.uniform1f(U.u_alpha,0.9);if(g.g.edge)this.bindEdges(g.g);gl.disable(gl.BLEND)}
  this.frames++;this.dirty=false}
 drawRaw(arr,pass,o){const gl=this.gl,U=this.U;if(!this.rawBuf)this.rawBuf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,this.rawBuf);gl.bufferData(gl.ARRAY_BUFFER,arr,gl.DYNAMIC_DRAW);
  const z=new Float32Array(arr.length/3*3);if(!this.zbuf)this.zbuf=gl.createBuffer();gl.uniform1f(U.u_pass,pass);gl.uniform1f(U.u_clipon,0);gl.uniform3fv(U.u_target,o.target);gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);
  gl.enableVertexAttribArray(this.loc.a_pos);gl.vertexAttribPointer(this.loc.a_pos,3,gl.FLOAT,false,0,0);for(const n of['a_nrm','a_snrm','a_misc'])gl.disableVertexAttribArray(this.loc[n]);
  gl.vertexAttrib3f(this.loc.a_nrm,0,1,0);gl.vertexAttrib3f(this.loc.a_snrm,0,1,0);gl.vertexAttrib4f(this.loc.a_misc,-1,9,0,0);gl.drawArrays(gl.TRIANGLES,0,arr.length/3);gl.depthMask(true);gl.disable(gl.BLEND);gl.uniform1f(U.u_clipon,this.clip.on?1:0)}
 bindDraw(m,mode,only){const gl=this.gl,L=this.loc;const at=(b,n,s)=>{gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.enableVertexAttribArray(n);gl.vertexAttribPointer(n,s,gl.FLOAT,false,0,0)};
  at(m.pos,L.a_pos,3);at(m.nrm,L.a_nrm,3);at(m.snrm,L.a_snrm,3);at(m.misc,L.a_misc,4);
  if(only===undefined){gl.drawArrays(mode,0,m.n);return}
  const ms=m.m.misc;let s=-1;for(let i=0;i<m.n;i++){const on=ms[4*i]===only;if(on&&s<0)s=i;if((!on||i===m.n-1)&&s>=0){gl.drawArrays(mode,s,(on?i+1:i)-s);s=-1}}}
 bindEdges(m){const gl=this.gl,L=this.loc;gl.bindBuffer(gl.ARRAY_BUFFER,m.edge.pos);gl.enableVertexAttribArray(L.a_pos);gl.vertexAttribPointer(L.a_pos,3,gl.FLOAT,false,0,0);
  for(const n of['a_nrm','a_snrm','a_misc'])gl.disableVertexAttribArray(L[n]);gl.vertexAttrib3f(L.a_nrm,0,1,0);gl.vertexAttrib3f(L.a_snrm,0,1,0);gl.vertexAttrib4f(L.a_misc,-1,0,0,0);gl.drawArrays(gl.LINES,0,m.edge.n*2)}
 loop(){const t0=performance.now();if(this.dirty||this.o.always){this.draw();const gl=this.gl;if(this.o.measure){gl.finish();this.ft.push(performance.now()-t0);if(this.ft.length>240)this.ft.shift()}}requestAnimationFrame(()=>this.loop())}
 // --- 조작 ---
 bind(){const cv=this.cv;let drag=null;cv.style.touchAction='none';cv.tabIndex=0;
  cv.addEventListener('pointerdown',e=>{cv.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,pan:e.shiftKey||e.button===2,moved:0};cv.focus()});
  cv.addEventListener('pointermove',e=>{if(!drag){this.hover(e);return}const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;drag.moved+=Math.abs(dx)+Math.abs(dy);
   if(drag.pan){const k=this.cam.dist*0.0016,az=this.cam.az,r=[Math.cos(az),0,-Math.sin(az)];this.cam.t=add(this.cam.t,add(mulv(r,-dx*k),[0,dy*k,0]))}else{this.cam.az-=dx*0.007;this.cam.el=Math.max(-1.4,Math.min(1.5,this.cam.el+dy*0.007))}this.dirty=true;this.o.onCamera&&this.o.onCamera()});
  cv.addEventListener('pointerup',e=>{if(drag&&drag.moved<4)this.click(e);drag=null});cv.addEventListener('contextmenu',e=>e.preventDefault());
  cv.addEventListener('wheel',e=>{e.preventDefault();this.cam.dist=Math.max(20,Math.min(60000,this.cam.dist*Math.exp(e.deltaY*0.0012)));this.dirty=true},{passive:false});
  cv.addEventListener('keydown',e=>{const k={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];if(k){this.cam.az+=k[0]*0.08;this.cam.el=Math.max(-1.4,Math.min(1.5,this.cam.el+k[1]*0.08));this.dirty=true;e.preventDefault()}
   else if(e.key==='+'||e.key==='='){this.cam.dist*=0.9;this.dirty=true}else if(e.key==='-'){this.cam.dist/=0.9;this.dirty=true}else if(e.key==='0'||e.key==='f'){this.fit(this.bb)}})}
 ray(e){const r=this.cv.getBoundingClientRect(),x=((e.clientX-r.left)/r.width)*2-1,y=1-((e.clientY-r.top)/r.height)*2,asp=this.cv.width/this.cv.height,f=Math.tan(this.cam.fov/2);
  const ev=this.eye(),z=norm(sub(ev,this.cam.t)),xx=norm(cross([0,1,0],z)),yy=cross(z,xx);const d=norm(add(add(mulv(xx,x*f*asp),mulv(yy,y*f)),mulv(z,-1)));return{o:ev,d}}
 pick(e){const {o,d}=this.ray(e);let best=null;const cp=this.clipPlane();
  for(const m of this.pickList){const P=m.pos,Mi=m.misc,n=P.length/9;for(let t=0;t<n;t++){const a=[P[9*t],P[9*t+1],P[9*t+2]],b=[P[9*t+3],P[9*t+4],P[9*t+5]],c=[P[9*t+6],P[9*t+7],P[9*t+8]];
    const e1=sub(b,a),e2=sub(c,a),h=cross(d,e2),det=dot(e1,h);if(Math.abs(det)<1e-12)continue;const f=1/det,s=sub(o,a),u=f*dot(s,h);if(u<0||u>1)continue;const q=cross(s,e1),v=f*dot(d,q);if(v<0||u+v>1)continue;const tt=f*dot(e2,q);if(tt<=0)continue;
    const p=add(o,mulv(d,tt));if(this.clip.on&&dot(cp.slice(0,3),p)>cp[3])continue;if(!best||tt<best.t)best={t:tt,p,part:Mi[12*t],mat:Mi[12*t+1]}}}return best}
 hover(e){if(!this.o.onHover)return;this.o.onHover(this.pick(e),e)}
 click(e){this.o.onPick&&this.o.onPick(this.pick(e),e)}
 shot(){return this.cv.toDataURL('image/png')}
 perf(){const a=this.ft.slice().sort((x,y)=>x-y);return a.length?{median_ms:a[a.length>>1],p95_ms:a[Math.floor(a.length*0.95)],n:a.length}:null}
 glInfo(){const gl=this.gl,x=gl.getExtension('WEBGL_debug_renderer_info');return x?gl.getParameter(x.UNMASKED_RENDERER_WEBGL):gl.getParameter(gl.RENDERER)}
}
window.PhysViewer=Viewer;window.PhysVec={add,sub,mulv,dot,cross,norm,len};
})();
"""
