import trimesh, numpy as np, zipfile
m=trimesh.load('/in/smile-logos-colour-152mm.obj',process=False)
vc=m.visual.to_color().vertex_colors  # sampled from texture
F=np.asarray(m.faces); V=np.asarray(m.vertices)
# merge positions
vr=np.round(V,4)
_,first,inv=np.unique(vr,axis=0,return_index=True,return_inverse=True)
inv=inv.reshape(-1)
Vm=V[first]; Fm=inv[F]
cols,cinv=np.unique(vc[:,:3],axis=0,return_inverse=True); cinv=cinv.reshape(-1)
# corner colour index per face
P=cinv[F]
print('verts',len(Vm),'faces',len(Fm),'colors',len(cols))
keep=(Fm[:,0]!=Fm[:,1])&(Fm[:,1]!=Fm[:,2])&(Fm[:,0]!=Fm[:,2]); Fm=Fm[keep]; P=P[keep]
print('faces after degenerate drop',len(Fm))
hexc=['#%02X%02X%02X'%tuple(c) for c in cols]
out=['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02"><resources>']
out.append('<m:colorgroup id="2">'+''.join('<m:color color="%s"/>'%h for h in hexc)+'</m:colorgroup>')
out.append('<object id="1" type="model" pid="2" pindex="0"><mesh><vertices>')
out.append('\n'.join('<vertex x="%.4f" y="%.4f" z="%.4f"/>'%tuple(v) for v in Vm))
out.append('</vertices><triangles>')
out.append('\n'.join('<triangle v1="%d" v2="%d" v3="%d" pid="2" p1="%d" p2="%d" p3="%d"/>'%(a,b,c,p,q,r) for (a,b,c),(p,q,r) in zip(Fm.tolist(),P[keep].tolist() if False else P.tolist())))
out.append('</triangles></mesh></object></resources><build><item objectid="1"/></build></model>')
ct='<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
rel='<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
with zipfile.ZipFile('/out/model.3mf','w',zipfile.ZIP_DEFLATED) as z:
    z.writestr('[Content_Types].xml',ct); z.writestr('_rels/.rels',rel); z.writestr('3D/3dmodel.model',''.join(out))
# VRML per-vertex colour (merged verts: colour = colour of first corner using it)
vcol=np.zeros((len(Vm),3),int)
vcol[Fm.reshape(-1)]=cols[P.reshape(-1)]
with open('/out/model.wrl','w') as f:
    f.write('#VRML V2.0 utf8\nShape{appearance Appearance{material Material{}}geometry IndexedFaceSet{solid FALSE colorPerVertex TRUE\ncoord Coordinate{point[\n')
    f.write(',\n'.join('%.4f %.4f %.4f'%tuple(v) for v in Vm))
    f.write(']}\ncolor Color{color[\n'+',\n'.join('%.4f %.4f %.4f'%tuple(c/255) for c in vcol)+']}\ncoordIndex[\n')
    f.write(',\n'.join('%d,%d,%d,-1'%tuple(t) for t in Fm.tolist()))
    f.write(']}}\n')
# verify
import re
with zipfile.ZipFile('/out/model.3mf') as z: s=z.read('3D/3dmodel.model').decode()
print('3mf: colorgroup',s.count('<m:color '),'tris',s.count('<triangle'),'bytes',len(s))
t=trimesh.load('/out/model.3mf',force='mesh'); print('reload ok',len(t.faces),t.bounds[1]-t.bounds[0])
print('palette sample',hexc[:3],'distinct',len(set(hexc)))
