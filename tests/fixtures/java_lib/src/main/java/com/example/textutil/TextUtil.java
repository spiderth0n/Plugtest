package com.example.textutil;

public final class TextUtil {
    private TextUtil() {}

    public static String reverse(String text) {
        return new StringBuilder(text).reverse().toString();
    }

    public static int vowels(String text) {
        int n = 0;
        for (char c : text.toLowerCase().toCharArray()) {
            if ("aeiou".indexOf(c) >= 0) n++;
        }
        return n;
    }

    public static double average(double a, double b) {
        return (a + b) / 2.0;
    }
}
