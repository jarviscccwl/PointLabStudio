"""Two repeatable, in-memory surveys of a synthetic valley."""

import numpy as np

from core.model.entities import CloudEntity, ScalarField


def valley_surveys():
    x, y = np.meshgrid(np.arange(-32, 32, .125) + .0625, np.arange(-21, 21, .125) + .0625)
    river = y - 4.5*np.sin(.12*x) - 1.8*np.cos(.27*x)
    bank = np.abs(river)
    channel = np.clip((bank-1.3)/4, 0, 1)
    base = (np.maximum(bank-1.4, 0)*.25 + 2.5*np.cos(.19*x+.15*y)
            + 2*np.sin(.09*y-.12*x) + 1.15*np.cos(.42*y+.2*x))
    terrain = channel * (base + 4.2 + .32*np.sin(1.5*x)*np.cos(.96*y)
                         + .18*np.sin(2.6*y+1.9*x)) - .04*x
    change = (3.5*np.exp(-((x+11)**2/34+(y-6)**2/14))
              - 2.8*np.exp(-((x-13)**2/36+(y+6)**2/22))) * channel
    rng = np.random.default_rng(310)
    texture = rng.normal(0, .035, x.shape)
    palette = np.array([[44, 111, 109], [82, 151, 115], [179, 184, 107],
                        [194, 150, 103], [214, 204, 185], [248, 248, 238]]) / 255

    def survey(title, z):
        height = np.clip((z + .04*x)/16, 0, 1)
        color = np.stack([np.interp(height, np.linspace(0, 1, len(c)), c) for c in palette.T], axis=-1)
        water = bank < 1.4
        color[water] = [.08, .57, .76]
        gy, gx = np.gradient(z, .125)
        light = (.79 + .27*(.7 - .55*gx + .45*gy) / np.sqrt(1+gx*gx+gy*gy)) + texture
        rgb = np.clip(color * light[..., None], 0, 1).reshape(-1, 3).astype(np.float32)
        xyz = np.stack([x, y, z], axis=-1).reshape(-1, 3).astype(np.float32)
        fields = {"rgb": ScalarField("rgb", rgb, "color"),
                  "elevation": ScalarField("elevation", xyz[:, 2])}
        return CloudEntity(title, xyz=xyz, fields=fields, color_mode="rgb",
                           info="合成地形 · 采样间距 0.125 m\n点击底部的「对比两期高程」，计算填挖方量。")

    return survey("河谷 · 上期", terrain), survey("河谷 · 本期", terrain+change)
