# Maven Jimple Dataset Generator

This Python script automates the process of creating a large-scale dataset of paired Java source code and its corresponding Jimple intermediate representation. It downloads specified Maven artifacts, extracts their source code, uses the Soot framework to convert the compiled bytecode to Jimple, and then aligns individual Java methods with their Jimple counterparts.

The resulting dataset is saved in a JSON Lines (`.jsonl`) format, making it suitable for training machine learning models for tasks like code translation, summarization, or analysis.

## 🌟 Key Features

- **Automated Pipeline:** Downloads source and binary JARs directly from Maven Central.
- **Source-to-Jimple Conversion:** Leverages the Soot framework to generate Jimple from compiled JARs.
- **Method-Level Pairing:** Intelligently aligns Java source methods with their generated Jimple code.
- **Parallel Processing:** Uses multi-threading to process multiple artifacts concurrently, significantly speeding up dataset generation.
- **Caching Mechanism:** Avoids re-processing artifacts that have already been converted, saving time and resources.
- **Progress Tracking:** Provides real-time progress bars using `tqdm` for downloads and processing steps.
- **Robust Logging:** Detailed logs are written to both a file and the console for easy debugging and monitoring.
- **Pre-configured Libraries:** Comes with a curated list of common and popular Java libraries to get started immediately.

## 📖 How It Works

The script follows a series of steps to build the dataset:

1.  **Define Artifacts:** A list of `MavenArtifact` objects (defined by `groupId`, `artifactId`, and `version`) specifies which libraries to process.
2.  **Verification (Optional but Recommended):** Before processing, the script can "ping" the Maven repository to ensure the JARs for each artifact are available.
3.  **Download Artifacts:** For each artifact, it downloads both the `-sources.jar` and the compiled `.jar` from the Maven Central repository.
4.  **Extract Sources:** The contents of the `-sources.jar` are extracted into a local directory.
5.  **Generate Jimple:** The Soot JAR is executed as a subprocess on the compiled `.jar`. This converts the Java bytecode into Jimple files and saves them to an output directory.
6.  **Parse and Pair:**
    - The script walks through all extracted `.java` files.
    - For each Java file, it parses the method definitions, their signatures, and bodies.
    - It finds the corresponding `.jimple` file and parses its method definitions.
    - It attempts to match Java methods to Jimple methods based on class and method name.
7.  **Create Dataset:** Each successful pair is formatted as a JSON object containing the class name, method name, Java source code, Jimple code, and file paths.
8.  **Save Output:** All JSON objects are appended to a single `jimple_dataset.jsonl` file in the output directory.

## 📋 Prerequisites

Before running the script, ensure you have the following installed:

1.  **Python 3.7+:** The script uses modern Python features like dataclasses and type hints.
2.  **Java Runtime Environment (JRE) or Java Development Kit (JDK) 8+:** Required to execute the Soot JAR. Make sure the `java` command is available in your system's PATH.
3.  **Soot JAR:** The core analysis framework. You need to download a pre-compiled Soot JAR.
    - **Download Link:** You can download the latest stable version from the [Soot release page on GitHub](https://github.com/soot-oss/soot/releases). For example, `soot-4.3.0.jar`.
    - Place the downloaded `soot.jar` (or similar name) in the project root directory.

### Python Dependencies

The script relies on several Python packages. Install them using pip:

```bash
pip install requests javalang tqdm
```

Alternatively, you can use the included `requirements.txt` file.

## 🚀 Setup and Installation

1.  **Clone or download this project** to your local machine.
2.  **Install Python dependencies** from the `requirements.txt` file:
    ```bash
    pip install -r requirements.txt
    ```
3.  **Ensure Java is installed** and the `java` command is accessible.
4.  **Download the Soot JAR** and place it in the project's root directory. The main script is configured by default to look for `./soot.jar`.

## 💻 Usage

1.  **(Optional) Customize Artifacts:** Open the script and edit the `get_common_libraries()` function to add, remove, or change the Maven artifacts you want to process.
2.  **Run the script:**
    ```bash
    python mvn-dataset-gen.py
    ```
    The script will start processing the list of artifacts. You will see progress bars for downloads and file processing.

3.  **Check the output:** The script creates an output directory (default: `./jimple_dataset/`) with the following structure:

    ```
    jimple_dataset/
    ├── compiled/          # Downloaded compiled JARs
    ├── dataset/
    │   └── jimple_dataset.jsonl  # The final dataset file
    ├── jimple_output/     # Generated Jimple files for each artifact
    │   └── processed_jars.json # Caching record for processed JARs
    ├── sources/           # Extracted Java source files
    └── maven_jimple_generator.log # The log file
    ```

### Dataset Format (`jimple_dataset.jsonl`)

Each line in the output file is a separate JSON object representing a paired method:

```json
{
  "class_name": "com.google.common.base.Ascii",
  "method_name": "toUpperCase",
  "parameters": [["char", "c"]],
  "java_source": "public static char toUpperCase(char c) {\n    return isLowerCase(c) ? (char) (c - 32) : c;\n}",
  "jimple_code": "public static char toUpperCase(char c) {\n    // ... Jimple representation ...\n}",
  "source_file": "/path/to/sources/Ascii.java",
  "jimple_file": "/path/to/jimple_output/Ascii.jimple"
}
{
  "class_name": "org.apache.commons.lang3.StringUtils",
  "method_name": "isEmpty",
  "parameters": [["java.lang.CharSequence", "cs"]],
  "java_source": "public static boolean isEmpty(CharSequence cs) {\n    return cs == null || cs.length() == 0;\n}",
  "jimple_code": "public static boolean isEmpty(CharSequence cs) {\n    // ... Jimple representation ...\n}",
  "source_file": "/path/to/sources/StringUtils.java",
  "jimple_file": "/path/to/jimple_output/StringUtils.jimple"
}
...
```

## ⚙️ Configuration

You can easily customize the script's behavior by modifying the `if __name__ == "__main__":` block at the bottom of the script:

-   `output_dir`: Change the main output directory where all artifacts and the dataset will be saved.
-   `soot_jar_path`: If your Soot JAR is located elsewhere or has a different name, update this path.
-   `max_workers`: Adjust the number of threads used for parallel processing. A good starting point is the number of cores on your CPU.
-   `get_common_libraries()`: This function defines the list of artifacts to process. Feel free to replace it with your own list of `MavenArtifact` objects.

## 📁 Project Structure

-   `mvn-dataset-gen.py`: The main Python script containing all the logic.
-   `README.md`: This file.
-   `soot.jar`: (You must download this) The Soot analysis framework JAR.

## 🔬 Code Structure

-   `MavenArtifact`: A `dataclass` representing a Maven coordinate (`groupId:artifactId:version`).
-   `MavenJimpleDatasetGenerator`: The primary class that orchestrates the entire dataset generation process. It handles downloading, extracting, running Soot, parsing, and saving the data.
-   `verify_artifacts()`: A helper function to check if the JARs for a list of artifacts are remotely available before starting the main process.
-   `get_common_libraries()`: A function that returns a list of common Java libraries for easy dataset generation.

---

## 📜 License

This project is provided as-is for educational and research purposes. Please check the licenses of the downloaded artifacts (Maven libraries, Soot) and comply with their terms. The script itself can be considered under the MIT License.
