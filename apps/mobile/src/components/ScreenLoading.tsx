import {
  ActivityIndicator,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type TextStyle,
  type ViewStyle,
} from "react-native";
import { colors, spacing } from "../theme/colors";
import { type } from "../theme/typography";

type Props = {
  label?: string;
  style?: StyleProp<ViewStyle>;
  labelStyle?: StyleProp<TextStyle>;
};

export function ScreenLoading({ label, style, labelStyle }: Props) {
  return (
    <View
      style={[styles.wrap, style]}
      accessibilityLabel={label ?? "Loading"}
      accessibilityRole="progressbar"
    >
      <ActivityIndicator color={colors.lime} size="large" />
      {label ? <Text style={[styles.label, labelStyle]}>{label}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    gap: spacing.md,
    padding: spacing.margin,
    backgroundColor: "transparent",
  },
  label: {
    ...type.bodySm,
    color: colors.lilac,
    textAlign: "center",
  },
});
