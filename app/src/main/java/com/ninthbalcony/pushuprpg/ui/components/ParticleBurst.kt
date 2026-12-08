package com.ninthbalcony.pushuprpg.ui.components

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import kotlin.random.Random

enum class BurstStyle { SPARKS, CONFETTI }

private class Particle(
    val angle: Float,
    val speed: Float,
    val size: Float,
    val color: Color,
    val spin: Float,
    val delay: Float,
)

/** 1 (common) .. 5 (legendary) from an item rarity string. */
fun rarityTier(rarity: String): Int = when (rarity) {
    "uncommon" -> 2
    "rare" -> 3
    "epic" -> 4
    "legendary" -> 5
    else -> 1
}

/**
 * One-shot particle burst drawn over its parent. Higher [tier] = more and larger particles.
 * SPARKS: bright glowing streaks flying out and falling (forging).
 * CONFETTI: coloured paper pieces shot up and fluttering down (prizes).
 */
@Composable
fun ParticleBurst(
    tier: Int,
    colors: List<Color>,
    style: BurstStyle,
    modifier: Modifier = Modifier,
    durationMs: Int = 1900,
) {
    val t = tier.coerceIn(1, 5)
    val particles = remember(t, style, colors) {
        val count = when (t) { 1 -> 26; 2 -> 44; 3 -> 72; 4 -> 115; else -> 180 }
        val sizeScale = 1f + (t - 1) * 0.3f
        val rnd = Random(System.nanoTime())
        List(count) {
            val sparks = style == BurstStyle.SPARKS
            // sparks: all directions; confetti: fan upwards
            val angle = if (sparks) rnd.nextFloat() * 2f * PI.toFloat()
                        else (-PI.toFloat() * (0.15f + rnd.nextFloat() * 0.7f))
            Particle(
                angle = angle,
                speed = (0.25f + rnd.nextFloat() * (0.35f + t * 0.07f)),
                size = (if (sparks) 2.5f + rnd.nextFloat() * 3f else 5f + rnd.nextFloat() * 6f) * sizeScale,
                color = colors[rnd.nextInt(colors.size)],
                spin = (rnd.nextFloat() - 0.5f) * 900f,
                delay = rnd.nextFloat() * (if (t >= 4) 0.35f else 0.15f),
            )
        }
    }
    val progress = remember { Animatable(0f) }
    LaunchedEffect(Unit) { progress.animateTo(1f, tween(durationMs, easing = LinearEasing)) }

    Canvas(modifier) {
        val p = progress.value
        val sparks = style == BurstStyle.SPARKS
        val origin = Offset(size.width / 2f, size.height * (if (sparks) 0.42f else 0.55f))
        val reach = size.minDimension
        for (pt in particles) {
            val lt = ((p - pt.delay) / (1f - pt.delay)).coerceIn(0f, 1f)
            if (lt <= 0f || lt >= 1f) continue
            val ease = 1f - (1f - lt) * (1f - lt)
            val dist = pt.speed * reach * ease * (if (sparks) 1.1f else 1.5f)
            val fall = (if (sparks) 0.35f else 0.95f) * size.height * lt * lt
            val pos = Offset(origin.x + cos(pt.angle) * dist, origin.y + sin(pt.angle) * dist + fall)
            val alpha = if (lt < 0.65f) 1f else ((1f - lt) / 0.35f)
            val s = pt.size.dp.toPx()
            if (sparks) {
                val len = s * (2.5f * (1f - lt) + 1f)
                val dx = cos(pt.angle) * len; val dy = sin(pt.angle) * len
                drawCircle(pt.color.copy(alpha = alpha * 0.25f), radius = s * 2.2f, center = pos)
                drawLine(pt.color.copy(alpha = alpha), pos, Offset(pos.x - dx, pos.y - dy), strokeWidth = s * 0.6f, cap = StrokeCap.Round)
                drawCircle(Color.White.copy(alpha = alpha), radius = s * 0.45f, center = pos)
            } else {
                rotate(pt.spin * lt, pos) {
                    drawRect(pt.color.copy(alpha = alpha), topLeft = Offset(pos.x - s / 2, pos.y - s / 3), size = Size(s, s * 0.66f))
                }
            }
        }
    }
}
