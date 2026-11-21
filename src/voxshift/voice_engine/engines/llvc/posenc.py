"""Encodage positionnel sinusoïdal, identique à speechbrain.lobes.models.transformer.Transformer.PositionalEncoding."""

import math

import torch
from torch import nn


class PositionalEncoding(nn.Module):
    def __init__(self, input_size: int, max_len: int = 2500):
        super().__init__()
        self.max_len = max_len
        pe = torch.zeros(self.max_len, input_size, requires_grad=False)
        positions = torch.arange(0, self.max_len).unsqueeze(1).float()
        denominator = torch.exp(torch.arange(0, input_size, 2).float() * -(math.log(10000.0) / input_size))
        pe[:, 0::2] = torch.sin(positions * denominator)
        pe[:, 1::2] = torch.cos(positions * denominator)
        self.register_buffer("pe", pe.unsqueeze(0))

    def forward(self, x):
        return self.pe[:, : x.size(1)].clone().detach()
