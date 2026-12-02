"""Headless orthographic rasterization of the renderer's positioned CAD meshes."""
from io import BytesIO

import numpy as np
from PIL import Image
from vtk.util.numpy_support import vtk_to_numpy


def render_png(meshes, bounds, width, height):
    # Two samples per axis keep narrow chamfers and circular outlines smooth.
    scale = 2
    nx, ny = width * scale, height * scale
    x0, y0, x1, y1 = bounds
    depth = np.full((ny, nx), -np.inf)
    pixels = np.zeros((ny, nx, 4), dtype=np.uint8)
    light = np.array([-.36, .49, .79])
    light /= np.linalg.norm(light)
    halfway = light + [0, 0, 1]
    halfway /= np.linalg.norm(halfway)
    for mesh, color in meshes:
        points = vtk_to_numpy(mesh.GetPoints().GetData()).astype(float)
        ids = vtk_to_numpy(mesh.GetPolys().GetConnectivityArray()).reshape(-1, 3)
        normals = np.cross(points[ids[:, 1]] - points[ids[:, 0]],
                           points[ids[:, 2]] - points[ids[:, 0]])
        normals /= np.maximum(np.linalg.norm(normals, axis=1)[:, None], 1e-15)
        # Vendor shells can be open. Shade either visible side and depth-test every face.
        normals[normals[:, 2] < 0] *= -1
        diffuse = .38 + .62 * np.maximum(normals @ light, 0)
        specular = .25 * np.maximum(normals @ halfway, 0) ** 35
        colors = (255 * np.clip(diffuse[:, None] * color + specular[:, None], 0, 1)).astype(np.uint8)
        points[:, 0] = (points[:, 0] - x0) * nx / (x1 - x0)
        points[:, 1] = (y1 - points[:, 1]) * ny / (y1 - y0)
        for triangle, rgb in zip(points[ids], colors):
            a, b, c = triangle
            u, v = b - a, c - a
            determinant = u[0] * v[1] - v[0] * u[1]
            if abs(determinant) < 1e-9:
                continue
            left, top = np.maximum(0, np.floor(triangle[:, :2].min(axis=0))).astype(int)
            right, bottom = np.minimum([nx, ny], np.ceil(triangle[:, :2].max(axis=0))).astype(int)
            if right <= left or bottom <= top:
                continue
            y, x = np.ogrid[top:bottom, left:right]
            dx, dy = x + .5 - a[0], y + .5 - a[1]
            s = (dx * v[1] - dy * v[0]) / determinant
            t = (dy * u[0] - dx * u[1]) / determinant
            z = a[2] + s * u[2] + t * v[2]
            tile = depth[top:bottom, left:right]
            visible = (s >= -1e-9) & (t >= -1e-9) & (s+t <= 1+1e-9) & (z > tile)
            tile[visible] = z[visible]
            pixels[top:bottom, left:right][visible] = [*rgb, 255]
    # Outline depth discontinuities on the material side of each edge.
    edge = np.zeros_like(depth, dtype=bool)
    for axis in (0, 1):
        for shift in (-1, 1):
            edge |= np.isfinite(depth) & (depth > np.roll(depth, shift, axis=axis) + .65)
    pixels[edge, :3] = (pixels[edge, :3] * .58).astype(np.uint8)
    buffer = BytesIO()
    Image.fromarray(pixels).resize((width, height), Image.Resampling.LANCZOS).save(buffer, format='PNG')
    return buffer.getvalue()
