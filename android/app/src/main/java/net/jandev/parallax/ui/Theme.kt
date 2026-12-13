package net.jandev.parallax.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

// Ruhige, papierartige Palette: wenig Farbe, damit die Bubble-Farben die einzigen Akzente sind.
private val Light = lightColorScheme(
    primary = Color(0xFF1F2328),
    onPrimary = Color(0xFFF6F4EF),
    secondary = Color(0xFF5B6470),
    background = Color(0xFFF6F4EF),
    onBackground = Color(0xFF1F2328),
    surface = Color(0xFFF6F4EF),
    onSurface = Color(0xFF1F2328),
    surfaceVariant = Color(0xFFE7E3DA),
    onSurfaceVariant = Color(0xFF5B6470),
    surfaceContainer = Color(0xFFEFECE5),
    outline = Color(0xFFCFC9BC),
    outlineVariant = Color(0xFFDDD8CD),
    error = Color(0xFFA33A2B),
    // Container explizit setzen, sonst greifen die lila Material-Standardfarben (FABs, Chips, Schalter)
    primaryContainer = Color(0xFFE2DED4),
    onPrimaryContainer = Color(0xFF1F2328),
    secondaryContainer = Color(0xFFE7E3DA),
    onSecondaryContainer = Color(0xFF1F2328),
    tertiary = Color(0xFF6B5B3E),
    tertiaryContainer = Color(0xFFEDE3CF),
    onTertiaryContainer = Color(0xFF2B2416),
    surfaceTint = Color(0xFF1F2328),
    surfaceContainerLowest = Color(0xFFFBFAF7),
    surfaceContainerLow = Color(0xFFF2F0EA),
    surfaceContainerHigh = Color(0xFFEAE6DE),
    surfaceContainerHighest = Color(0xFFE4E0D6),
    inverseSurface = Color(0xFF2A2E33),
    inverseOnSurface = Color(0xFFF6F4EF),
)

private val Dark = darkColorScheme(
    primary = Color(0xFFE8E4DA),
    onPrimary = Color(0xFF15171A),
    secondary = Color(0xFF9AA3AE),
    background = Color(0xFF15171A),
    onBackground = Color(0xFFE8E4DA),
    surface = Color(0xFF15171A),
    onSurface = Color(0xFFE8E4DA),
    surfaceVariant = Color(0xFF262A2F),
    onSurfaceVariant = Color(0xFF9AA3AE),
    surfaceContainer = Color(0xFF1C1F23),
    outline = Color(0xFF3A3F46),
    outlineVariant = Color(0xFF2C3036),
    error = Color(0xFFE2836F),
    primaryContainer = Color(0xFF33383F),
    onPrimaryContainer = Color(0xFFE8E4DA),
    secondaryContainer = Color(0xFF2C3036),
    onSecondaryContainer = Color(0xFFE8E4DA),
    tertiary = Color(0xFFD9C49A),
    tertiaryContainer = Color(0xFF3B3427),
    onTertiaryContainer = Color(0xFFF1E6CF),
    surfaceTint = Color(0xFFE8E4DA),
    surfaceContainerLowest = Color(0xFF101214),
    surfaceContainerLow = Color(0xFF191B1F),
    surfaceContainerHigh = Color(0xFF22262A),
    surfaceContainerHighest = Color(0xFF2A2E33),
    inverseSurface = Color(0xFFE8E4DA),
    inverseOnSurface = Color(0xFF15171A),
)

private val Serif = FontFamily.Serif

private val AppTypography = Typography().let { t ->
    t.copy(
        headlineSmall = TextStyle(fontFamily = Serif, fontWeight = FontWeight.SemiBold, fontSize = 24.sp, lineHeight = 30.sp),
        titleLarge = TextStyle(fontFamily = Serif, fontWeight = FontWeight.SemiBold, fontSize = 21.sp, lineHeight = 27.sp),
        titleMedium = TextStyle(fontFamily = Serif, fontWeight = FontWeight.Medium, fontSize = 18.sp, lineHeight = 24.sp),
        bodyLarge = t.bodyLarge.copy(fontSize = 16.sp, lineHeight = 24.sp),
        labelSmall = t.labelSmall.copy(letterSpacing = 0.6.sp),
    )
}

@Composable
fun ParallaxTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light, typography = AppTypography, content = content)
}
