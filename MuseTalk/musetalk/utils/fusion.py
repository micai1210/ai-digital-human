"""
MuseTalk 推理阶段的算子融合 / 常量折叠。

推理热路径是 PE -> UNet(单步, timestep 恒为 0) -> VAE decoder -> 后处理，
这里做的都是数学上等价的改写：

1. 时间嵌入折叠：timestep 恒为 0，每个 ResnetBlock2D 里
   conv1(x) + time_emb_proj(silu(temb)) 的第二项是常量，直接折进 conv1.bias，
   整条 time_proj/time_embedding/silu/linear/add 链在推理时消失。
2. QKV 融合：self-attn 的 Q/K/V 三个 Linear 合成一个 GEMM，cross-attn 的 K/V 合成一个。
3. VAE 缩放折叠：decode 前的 latents * (1/scaling_factor) 折进 post_quant_conv 权重。
4. 后处理融合：(x/2+0.5).clamp(0,1)*255 -> round -> uint8 -> RGB2BGR -> NHWC
   在 GPU 上一次完成，回传 uint8（PCIe 数据量是原来 float32 的 1/4）。
5. 可选 torch.compile：Inductor 进一步融合 GroupNorm+SiLU、残差相加、GEGLU 等逐元素算子，
   配合 CUDA Graph 消除 kernel launch 开销。末批补齐到固定 batch，避免重复编译。
"""
import copy
import types

import torch
import torch.nn as nn
from diffusers.models.resnet import ResnetBlock2D


def _resnet_forward_no_temb(self, input_tensor, temb=None, *args, **kwargs):
    return ResnetBlock2D.forward(self, input_tensor, None)


@torch.no_grad()
def fold_timestep_embedding(unet_model, timesteps):
    """把常量 timestep 对应的 time_emb_proj(silu(temb)) 折进每个 ResnetBlock2D 的 conv1.bias。"""
    resnets = [m for m in unet_model.modules()
               if isinstance(m, ResnetBlock2D) and m.time_emb_proj is not None]
    if not resnets:
        return 0
    for m in resnets:
        if m.time_embedding_norm != "default":
            raise NotImplementedError(f"unsupported time_embedding_norm: {m.time_embedding_norm}")

    # 用一次真实前向抓取每个 resnet 收到的 temb，保证和原始计算路径完全一致
    captured = {}

    def hook(mod, args, kwargs):
        captured[id(mod)] = args[1] if len(args) > 1 else kwargs["temb"]

    hooks = [m.register_forward_pre_hook(hook, with_kwargs=True) for m in resnets]
    cfg = unet_model.config
    dtype, device = unet_model.dtype, unet_model.device
    sample = torch.zeros(1, cfg.in_channels, 32, 32, dtype=dtype, device=device)
    ehs = torch.zeros(1, 1, cfg.cross_attention_dim, dtype=dtype, device=device)
    try:
        unet_model(sample, timesteps.to(device), encoder_hidden_states=ehs)
    finally:
        for h in hooks:
            h.remove()

    for m in resnets:
        temb = captured[id(m)][:1].float()
        if not m.skip_time_act:
            temb = m.nonlinearity(temb)
        proj = m.time_emb_proj
        bias = nn.functional.linear(temb, proj.weight.float(),
                                    None if proj.bias is None else proj.bias.float())[0]
        conv = m.conv1
        if conv.bias is None:
            conv.bias = nn.Parameter(torch.zeros(conv.out_channels, dtype=conv.weight.dtype, device=conv.weight.device))
        conv.bias.copy_((conv.bias.float() + bias).to(conv.bias.dtype))
        m.time_emb_proj = None
        m.forward = types.MethodType(_resnet_forward_no_temb, m)
    return len(resnets)


class FusedMuseTalk(nn.Module):
    """PE + UNet + VAE decoder + 后处理 的融合推理模块。

    注意：会就地修改 unet.model（折叠时间嵌入、融合 QKV），之后请只通过本模块调用 UNet。
    VAE 只读取 decoder 并复制一份 post_quant_conv，vae.encode / decode_latents 不受影响。
    """

    def __init__(self, vae, unet, pe, timesteps, batch_size, use_compile=None, channels_last=None):
        super().__init__()
        self.unet = unet.model.eval()
        self.batch_size = batch_size
        self.n_folded = fold_timestep_embedding(self.unet, timesteps)
        self.unet.fuse_qkv_projections()
        self.register_buffer("timesteps", timesteps.clone(), persistent=False)
        self.register_buffer("pe", pe.pe.to(device=self.unet.device, dtype=self.unet.dtype), persistent=False)

        vae_model = vae.vae
        self.vae_dtype = vae_model.dtype
        self.decoder = vae_model.decoder
        if getattr(vae_model, "original_attn_processors", None) is None:
            vae_model.fuse_qkv_projections()
        pqc = copy.deepcopy(vae_model.post_quant_conv)
        with torch.no_grad():
            pqc.weight.copy_((pqc.weight.float() / vae.scaling_factor).to(pqc.weight.dtype))
        self.post_quant_conv = pqc

        # eager 下 GroupNorm 对 NHWC 支持差，channels_last 反而略慢；只在编译时默认开启
        if channels_last is None:
            channels_last = bool(use_compile)
        self.channels_last = channels_last
        if channels_last:
            self.unet.to(memory_format=torch.channels_last)
            self.decoder.to(memory_format=torch.channels_last)

        # use_compile: None 不编译；或 torch.compile 的 mode，如 "default" / "reduce-overhead"(带 CUDA Graph)
        self._run = torch.compile(self._forward, mode=use_compile, dynamic=False) if use_compile else self._forward

    def _forward(self, whisper_batch, latent_batch):
        audio = whisper_batch + self.pe[:, :whisper_batch.shape[1]]
        if self.channels_last:
            latent_batch = latent_batch.contiguous(memory_format=torch.channels_last)
        pred = self.unet(latent_batch, self.timesteps, encoder_hidden_states=audio).sample
        image = self.decoder(self.post_quant_conv(pred.to(self.vae_dtype)))
        image = (image / 2 + 0.5).clamp(0, 1).float()
        image = (image * 255).round().to(torch.uint8)
        return image.flip(1).permute(0, 2, 3, 1).contiguous()  # BGR, NHWC

    @torch.no_grad()
    def forward(self, whisper_batch, latent_batch):
        """返回 uint8 BGR numpy，形状 (B, 256, 256, 3)。"""
        n = whisper_batch.shape[0]
        device = self.pe.device
        whisper_batch = whisper_batch.to(device=device, dtype=self.pe.dtype, non_blocking=True)
        latent_batch = latent_batch.to(device=device, dtype=self.unet.dtype, non_blocking=True)
        if n < self.batch_size:  # 末批补齐，保持静态形状
            pad = self.batch_size - n
            whisper_batch = torch.cat([whisper_batch, whisper_batch[-1:].expand(pad, *whisper_batch.shape[1:])])
            latent_batch = torch.cat([latent_batch, latent_batch[-1:].expand(pad, *latent_batch.shape[1:])])
        out = self._run(whisper_batch, latent_batch)
        return out[:n].cpu().numpy()

    def warmup(self, seq_len=50, latent_hw=32, iters=3):
        cfg = self.unet.config
        w = torch.zeros(self.batch_size, seq_len, cfg.cross_attention_dim, device=self.pe.device, dtype=self.pe.dtype)
        l = torch.zeros(self.batch_size, cfg.in_channels, latent_hw, latent_hw, device=self.pe.device, dtype=self.unet.dtype)
        for _ in range(iters):
            self(w, l)