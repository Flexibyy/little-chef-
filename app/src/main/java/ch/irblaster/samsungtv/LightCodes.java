package ch.irblaster.samsungtv;

/**
 * Verbreitete NEC-Codes für Lichterketten / LED-Strips (Schreibweise wie IRremote, 32 Bit MSB zuerst).
 * {Beschriftung, Code, Tastenfarbe}
 */
final class LightCodes {

    private LightCodes() { }

    /** Frei anlernbare Tasten für die eigene Fernbedienung. */
    static final String[] SLOTS = {
            "Ein", "Aus", "Modus",
            "Heller", "Dunkler", "Timer",
            "Taste 7", "Taste 8", "Taste 9",
    };

    private static final String G = "#2A2F36";

    /** Standard 24-Tasten-RGB-Fernbedienung (Adresse 0x00 / 0xF7). */
    static final Object[][] KEYS_24 = {
            {"Hell +", 0x00F700FFL, G}, {"Hell −", 0x00F7807FL, G}, {"AUS", 0x00F740BFL, "#5F6368"}, {"EIN", 0x00F7C03FL, "#1E8E3E"},
            {"R", 0x00F720DFL, "#E53935"}, {"G", 0x00F7A05FL, "#43A047"}, {"B", 0x00F7609FL, "#1E88E5"}, {"W", 0x00F7E01FL, "#FFFFFF"},
            {"", 0x00F710EFL, "#FB8C00"}, {"", 0x00F7906FL, "#66BB6A"}, {"", 0x00F750AFL, "#3949AB"}, {"Flash", 0x00F7D02FL, G},
            {"", 0x00F730CFL, "#FFA726"}, {"", 0x00F7B04FL, "#26C6DA"}, {"", 0x00F7708FL, "#8E24AA"}, {"Strobe", 0x00F7F00FL, G},
            {"", 0x00F708F7L, "#FFB74D"}, {"", 0x00F78877L, "#0097A7"}, {"", 0x00F748B7L, "#AB47BC"}, {"Fade", 0x00F7C837L, G},
            {"", 0x00F728D7L, "#FFEE58"}, {"", 0x00F7A857L, "#00838F"}, {"", 0x00F76897L, "#EC407A"}, {"Smooth", 0x00F7E817L, G},
    };

    /** Standard 44-Tasten-RGB-Fernbedienung (Adresse 0x00 / 0xFF), wichtigste Tasten. */
    static final Object[][] KEYS_44 = {
            {"Hell +", 0x00FF3AC5L, G}, {"Hell −", 0x00FFBA45L, G}, {"▶‖", 0x00FF827DL, G}, {"Power", 0x00FF02FDL, "#D93025"},
            {"R", 0x00FF1AE5L, "#E53935"}, {"G", 0x00FF9A65L, "#43A047"}, {"B", 0x00FFA25DL, "#1E88E5"}, {"W", 0x00FF22DDL, "#FFFFFF"},
            {"Jump3", 0x00FF20DFL, G}, {"Jump7", 0x00FFA05FL, G}, {"Fade3", 0x00FF609FL, G}, {"Fade7", 0x00FFE01FL, G},
            {"Schnell", 0x00FFE817L, G}, {"Langsam", 0x00FFC837L, G}, {"Auto", 0x00FFF00FL, G}, {"Flash", 0x00FFD02FL, G},
    };
}
