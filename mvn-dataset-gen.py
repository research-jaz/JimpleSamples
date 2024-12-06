import os
import requests
import subprocess
import logging
import time
from pathlib import Path
import javalang
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Tuple, Optional, Iterator
import zipfile
import tempfile
import shutil
from dataclasses import dataclass
from tqdm import tqdm

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('maven_jimple_generator.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

@dataclass
class MavenArtifact:
    group_id: str
    artifact_id: str
    version: str

    def get_urls(self) -> tuple[str, str]:
        """Generate Maven repository URLs for source and compiled JARs."""
        base_url = f"https://repo.maven.apache.org/maven2/{self.group_id.replace('.', '/')}/{self.artifact_id}/{self.version}"
        source_jar = f"{base_url}/{self.artifact_id}-{self.version}-sources.jar"
        compiled_jar = f"{base_url}/{self.artifact_id}-{self.version}.jar"
        return source_jar, compiled_jar

    def __str__(self) -> str:
        return f"{self.group_id}:{self.artifact_id}:{self.version}"

class MavenJimpleDatasetGenerator:
    def __init__(self, output_dir: str, soot_jar_path: str):
        self.output_dir = Path(output_dir)
        self.soot_jar_path = Path(soot_jar_path)
        self.source_dir = self.output_dir / "sources"
        self.compiled_dir = self.output_dir / "compiled"
        self.jimple_output_dir = self.output_dir / "jimple_output"
        self.dataset_dir = self.output_dir / "dataset"
        
        if not self.soot_jar_path.exists():
            raise FileNotFoundError(f"Soot JAR not found at {self.soot_jar_path}")
        
        # Create necessary directories
        for dir_path in [self.source_dir, self.compiled_dir, 
                        self.jimple_output_dir, self.dataset_dir]:
            dir_path.mkdir(parents=True, exist_ok=True)
            logger.info(f"Created directory: {dir_path}")

        # Create a file to track processed JARs
        self.processed_jars_file = self.jimple_output_dir / "processed_jars.json"
        if not self.processed_jars_file.exists():
            self.processed_jars_file.write_text("{}")

    def _load_processed_jars(self) -> Dict[str, str]:
        """Load the record of previously processed JARs and their timestamps."""
        try:
            return json.loads(self.processed_jars_file.read_text())
        except Exception as e:
            logger.warning(f"Failed to load processed jars record: {e}")
            return {}

    def _save_processed_jars(self, processed_jars: Dict[str, str]):
        """Save the record of processed JARs."""
        try:
            self.processed_jars_file.write_text(json.dumps(processed_jars, indent=2))
        except Exception as e:
            logger.error(f"Failed to save processed jars record: {e}")

    def _get_jar_hash(self, jar_path: Path) -> str:
        """Get a hash of the JAR file for change detection."""
        try:
            return f"{jar_path.stat().st_size}_{jar_path.stat().st_mtime}"
        except Exception as e:
            logger.error(f"Failed to get jar hash: {e}")
            return ""

    def download_maven_artifact(self, url: str, desc: Optional[str] = None) -> Path:
        """Download a jar file from Maven repository with progress tracking."""
        local_path = self.compiled_dir / url.split('/')[-1]
        if local_path.exists():
            # logger.debug(f"Using cached artifact: {local_path}")
            return local_path
            
        logger.info(f"Downloading artifact from {url}")
        response = requests.get(url, stream=True)
        response.raise_for_status()
        
        total_size = int(response.headers.get('content-length', 0))
        block_size = 8192
        
        with open(local_path, 'wb') as f:
            with tqdm(total=total_size, unit='iB', unit_scale=True, desc=desc or "Downloading") as pbar:
                for chunk in response.iter_content(chunk_size=block_size):
                    f.write(chunk)
                    pbar.update(len(chunk))
        
        logger.info(f"Downloaded artifact to {local_path}")
        return local_path

    def extract_sources(self, sources_jar: Path) -> Path:
        """Extract Java source files from sources jar with cleanup."""
        extract_dir = self.source_dir / sources_jar.stem.replace('-sources', '')
        
        if extract_dir.exists():
            logger.info(f"Cleaning existing directory: {extract_dir}")
            shutil.rmtree(extract_dir)
        
        extract_dir.mkdir(parents=True)
        logger.info(f"Extracting sources from {sources_jar} to {extract_dir}")
        
        try:
            with zipfile.ZipFile(sources_jar, 'r') as zip_ref:
                zip_ref.extractall(extract_dir)
        except Exception as e:
            logger.error(f"Failed to extract sources from {sources_jar}: {str(e)}")
            if extract_dir.exists():
                shutil.rmtree(extract_dir)
            raise
            
        return extract_dir



    def generate_jimple(self, jar_path: Path) -> Path:
        """Generate Jimple files with caching and verification."""
        output_dir = self.jimple_output_dir / jar_path.stem
        
        # Load record of processed JARs
        processed_jars = self._load_processed_jars()
        current_hash = self._get_jar_hash(jar_path)
        
        # Check if we've already processed this JAR and it hasn't changed
        if jar_path.stem in processed_jars:
            if processed_jars[jar_path.stem] == current_hash:
                if output_dir.exists() and any(output_dir.iterdir()):
                    logger.info(f"Using cached Jimple files for {jar_path.stem}")
                    return output_dir
                else:
                    logger.warning(f"Cached Jimple directory is empty for {jar_path.stem}, regenerating")
            else:
                logger.info(f"JAR file {jar_path.stem} has changed, regenerating Jimple")
        
        # Clear existing output directory if it exists
        if output_dir.exists():
            logger.info(f"Cleaning existing Jimple output directory: {output_dir}")
            shutil.rmtree(output_dir)
        
        output_dir.mkdir(parents=True)
        logger.info(f"Generating Jimple files for {jar_path}")
        
        cmd = [
            "java", "-jar", str(self.soot_jar_path),
            "-allow-phantom-refs",
            "-process-dir", str(jar_path),
            "-src-prec", "class",
            "-f", "J",
            "-process-multiple-dex",
            "-output-dir", str(output_dir),
            "-keep-line-number",
            "-output-format", "jimple"
        ]
        
        try:
            result = subprocess.run(cmd, check=True, capture_output=True, text=True)
            if result.stderr:
                logger.warning(f"Soot warnings: {result.stderr}")
            
            # Verify Jimple files were generated
            if not any(output_dir.iterdir()):
                raise Exception("No Jimple files were generated")
            
            # Update processed JARs record
            processed_jars[jar_path.stem] = current_hash
            self._save_processed_jars(processed_jars)
            
            return output_dir
            
        except subprocess.CalledProcessError as e:
            logger.error(f"Soot execution failed: {e.stderr}")
            if output_dir.exists():
                shutil.rmtree(output_dir)
            raise
        except Exception as e:
            logger.error(f"Failed to generate Jimple files: {e}")
            if output_dir.exists():
                shutil.rmtree(output_dir)
            raise

    def parse_java_method(self, java_file: Path) -> List[Dict]:
        """Extract methods from Java source file with improved parsing."""
        # logger.debug(f"\nParsing Java file: {java_file}")
        try:
            with open(java_file, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # logger.debug("Successfully read file content")
            
            try:
                tree = javalang.parse.parse(content)
                # logger.debug("Successfully parsed Java syntax tree")
            except Exception as e:
                logger.error(f"Failed to parse Java file: {java_file}");
                return []
            
            methods = []
            
            # Get package name
            package_name = ""
            if tree.package:
                package_name = str(tree.package.name)
                # logger.debug(f"Found package name: {package_name}")
            
            for path, node in tree.filter(javalang.tree.ClassDeclaration):
                class_name = f"{package_name}.{node.name}" if package_name else node.name
                # logger.debug(f"Processing class: {class_name}")
                
                if not node.methods:
                    # logger.debug(f"No methods found in class {class_name}")
                    continue
                
                for method in node.methods:
                    try:
                        # Skip constructors if needed
                        # if method.name == class_name.split('.')[-1]:
                        #     continue
                        
                        # Get method body
                        start_line = method.position.line - 1
                        content_lines = content.splitlines()
                        method_lines = []
                        brace_count = 0
                        
                        for line in content_lines[start_line:]:
                            method_lines.append(line)
                            brace_count += line.count('{') - line.count('}')
                            if brace_count == 0 and len(method_lines) > 1:
                                break
                        
                        method_body = '\n'.join(method_lines)
                        
                        # Get parameters
                        parameters = []
                        if method.parameters:
                            for param in method.parameters:
                                param_type = param.type.name if hasattr(param.type, 'name') else str(param.type)
                                parameters.append((param_type, param.name))
                        method_body = method_body.replace("\n    ", "\n").strip()

                        
                        methods.append({
                            "class_name": class_name,
                            "method_name": method.name,
                            "parameters": parameters,
                            "body": method_body,
                            "file_path": str(java_file)
                        })
                        # logger.debug(f"Added method: {method.name}")
                    except Exception as e:
                        logger.warning(f"Failed to process method {method.name}: {str(e)}")
                        continue
            
            # logger.debug(f"Successfully parsed {len(methods)} methods from {java_file}")
            return methods
            
        except Exception as e:
            logger.error(f"Failed to parse Java file {java_file}: {str(e)}")
            return []


    def _extract_method_info(self, node: javalang.tree.MethodDeclaration, 
                           class_node: javalang.tree.ClassDeclaration,
                           content: str) -> Optional[Dict]:
        """Helper method to extract method information."""
        try:
            start_line = node.position.line - 1
            end_line = self._find_method_end(content.splitlines(), start_line)
            
            if end_line is None:
                logger.warning(f"Could not find end of method {node.name}")
                return None
            
            method_body = '\n'.join(content.splitlines()[start_line:end_line + 1])
            
            return {
                "class_name": class_node.name,
                "method_name": node.name,
                "body": method_body,
                "parameters": [
                    (param.type.name, param.name) 
                    for param in node.parameters
                ] if node.parameters else []
            }
        except Exception as e:
            logger.warning(f"Failed to extract method info: {str(e)}")
            return None

    def _find_method_end(self, lines: List[str], start_line: int) -> Optional[int]:
        """Helper method to find the end of a method."""
        bracket_count = 0
        for i, line in enumerate(lines[start_line:], start_line):
            for char in line:
                if char == '{':
                    bracket_count += 1
                elif char == '}':
                    bracket_count -= 1
                    if bracket_count == 0:
                        return i
        return None

    def parse_jimple_method(self, jimple_file: Path) -> List[Dict]:
        """Extract methods from Jimple file with improved signature parsing."""
        # logger.debug(f"\nParsing Jimple file: {jimple_file}")
        try:
            with open(jimple_file, 'r', encoding='utf-8') as f:
                content = f.read()
                # logger.debug(f"Successfully read Jimple file: {len(content)} bytes")
            
            methods = []
            current_method = []
            in_method = False
            class_name = None
            
            # Helper function to check if a line is a method declaration
            def is_method_declaration(line: str) -> bool:
                if not any(modifier in line for modifier in ['public', 'private', 'protected']):
                    return False
                    
                # Must contain an opening parenthesis
                if '(' not in line:
                    return False
                    
                # Check for return type by looking for spaces between class name parts
                parts = line.split('(')[0].split()
                # Must have at least: [modifier] [return_type] [method_name]
                return len(parts) >= 3
            
            content_lines = content.splitlines()
            i = 0
            while i < len(content_lines):
                line = content_lines[i].strip()
                
                # Find class declaration
                if "class " in line and not class_name:
                    class_parts = line.split("class ")[1]
                    class_name = class_parts.split(" extends ")[0].strip()
                    # logger.debug(f"Found class: {class_name}")
                
                # Method detection with improved signature parsing
                if is_method_declaration(line):
                    in_method = True
                    current_method = [line]
                    
                    # Extract method name - last part before the opening parenthesis
                    signature = line.split('(')[0]
                    method_name = signature.split()[-1]
                    if '.' in method_name:  # Handle case where method name includes class path
                        method_name = method_name.split('.')[-1]
                    
                    # logger.debug(f"Found method: {method_name}")
                    # logger.debug(f"Full signature: {line}")
                    
                    # Continue reading until method end
                    brace_count = line.count('{')
                    while i < len(content_lines) - 1:
                        i += 1
                        line = content_lines[i]
                        current_method.append(line)
                        brace_count += line.count('{') - line.count('}')
                        
                        if brace_count <= 0:
                            method_content = '\n'.join(current_method).replace("\n    ", "\n").replace("\n\n", "\n").strip()
                            methods.append({
                                "class_name": class_name,
                                "method_name": method_name,
                                "body": method_content,
                                "file_path": str(jimple_file)
                            })
                            # logger.debug(f"Added method {method_name}")
                            in_method = False
                            break
                
                i += 1
            
            # logger.debug(f"Parsed {len(methods)} methods from Jimple file")
            # for method in methods:
                # logger.debug(f"Found Jimple method: {method['class_name']}.{method['method_name']}")
            return methods
            
        except Exception as e:
            logger.error(f"Error parsing Jimple file {jimple_file}: {str(e)}", exc_info=True)
            return []
    
    def _process_java_file(self, java_file: Path, source_dir: Path, jimple_dir: Path) -> List[Dict]:
        """Helper method to process a single Java file."""
        try:
            # Read package declaration
            with open(java_file, 'r', encoding='utf-8') as f:
                content = f.read()
                package_line = next((line.strip() for line in content.split('\n') 
                                  if line.strip().startswith('package ')), None)
                
            # logger.debug(f"\n{'='*80}\nProcessing Java file: {java_file}")
            # logger.debug(f"Package declaration: {package_line}")
            
            if package_line:
                package_name = package_line[8:].rstrip(';')
                # logger.debug(f"Extracted package name: {package_name}")
            else:
                logger.warning(f"No package declaration found in {java_file}")
                package_name = ""
            
            # Construct the full class name with package
            class_name = f"{package_name}.{java_file.stem}" if package_name else java_file.stem
            
            potential_paths = [
                jimple_dir / Path(f"{class_name.replace('/', '.')}.jimple"),
            ]
            
            # Also search for dot-based path
            dot_path_str = class_name.replace('/', '.')
            potential_paths.append(jimple_dir / f"{dot_path_str}.jimple")
            
            # Also try to find the file by listing directory contents
            actual_files = list(jimple_dir.rglob("*.jimple"))
            for file in actual_files:
                # Try to match by class name
                if java_file.stem in file.stem:
                    # logger.debug(f"Found potential match by name: {file}")
                    potential_paths.append(file)
            
            jimple_file = next((p for p in potential_paths if p.exists()), None)
            
            if not jimple_file:
                # Try one last method - search for the file directly
                possible_matches = [f for f in actual_files if java_file.stem in f.stem]
                if possible_matches:
                    jimple_file = possible_matches[0]
                else:
                    # logger.debug("No matching Jimple file found after all attempts")
                    return []
            
            # Parse methods
            java_methods = self.parse_java_method(java_file)
            # logger.debug(f"Parsed {len(java_methods)} Java methods.")
            
            jimple_methods = self.parse_jimple_method(jimple_file)
            # logger.debug(f"Parsed {len(jimple_methods)} Jimple methods.")
            
            # Try to match methods
            entries = self.create_dataset_entry(java_methods, jimple_methods)
            # logger.debug(f"Created {len(entries)} matches between Java and Jimple methods")
            
            return entries
            
        except Exception as e:
            logger.error(f"Error processing Java file {java_file}: {str(e)}", exc_info=True)
            return []

    def create_dataset_entry(self, java_methods: List[Dict], jimple_methods: List[Dict]) -> List[Dict]:
        """Create paired dataset entries with improved matching logic."""
        dataset = []
        
        for java_method in java_methods:
            java_class = java_method["class_name"]
            java_method_name = java_method["method_name"]
            
            # Try different matching strategies
            matching_jimple = None
            
            # Strategy 1: Exact match
            matching_jimple = next(
                (j for j in jimple_methods 
                 if j["method_name"] == java_method_name),
                None
            )
            
            if matching_jimple:
                entry = {
                    "class_name": java_class,
                    "method_name": java_method_name,
                    "parameters": java_method.get("parameters", []),
                    "java_source": java_method["body"],
                    "jimple_code": matching_jimple["body"],
                    "source_file": java_method.get("file_path", ""),
                    "jimple_file": matching_jimple.get("file_path", "")
                }
                dataset.append(entry)
                # logger.debug(f"Matched method {java_method_name} in class {java_class}")
            # else:
                # logger.debug(f"No matching Jimple method found for {java_class}.{java_method_name}")
        
        return dataset

    def process_maven_artifact(self, artifact: MavenArtifact) -> List[Dict]:
        """Process Maven artifact with improved debugging."""
        logger.info(f"Processing Maven artifact: {artifact}")
        try:
            source_url, compiled_url = artifact.get_urls()
            
            # Download both JARs with progress bars
            source_jar = self.download_maven_artifact(source_url, f"Downloading {artifact.artifact_id} sources")
            compiled_jar = self.download_maven_artifact(compiled_url, f"Downloading {artifact.artifact_id} compiled")
            
            # Extract source files
            source_dir = self.extract_sources(source_jar)
            
            # Generate Jimple
            jimple_dir = self.generate_jimple(compiled_jar)
            
            dataset_entries = []
            java_files = list(source_dir.rglob("*.java"))
            logger.info(f"Found {len(java_files)} Java files in {source_dir}")
            
            with tqdm(total=len(java_files), desc=f"Processing {artifact.artifact_id}") as pbar:
                for java_file in java_files:
                    try:
                        entries = self._process_java_file(java_file, source_dir, jimple_dir)
                        # if entries:
                            # logger.debug(f"Generated {len(entries)} entries from {java_file}")
                        dataset_entries.extend(entries)
                    except Exception as e:
                        logger.error(f"Error processing file {java_file}: {str(e)}", exc_info=True)
                    finally:
                        pbar.update(1)
            
            logger.info(f"Generated {len(dataset_entries)} entries from {artifact}")
            return dataset_entries
            
        except Exception as e:
            logger.error(f"Failed to process Maven artifact {artifact}: {str(e)}", exc_info=True)
            return []

    def generate_dataset(self, artifacts: List[MavenArtifact], max_workers: int = 4):
        """Generate the complete dataset from multiple Maven artifacts with improved concurrency."""
        logger.info(f"Starting dataset generation with {len(artifacts)} artifacts")
        start_time = time.time()
        all_entries = []
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_artifact = {
                executor.submit(self.process_maven_artifact, artifact): artifact
                for artifact in artifacts
            }
            
            for future in tqdm(as_completed(future_to_artifact), 
                             total=len(artifacts),
                             desc="Processing artifacts"):
                artifact = future_to_artifact[future]
                try:
                    entries = future.result()
                    all_entries.extend(entries)
                    logger.info(f"Processed {artifact}: {len(entries)} entries generated")
                except Exception as e:
                    logger.error(f"Failed to process {artifact}: {str(e)}")
        
        # Save dataset
        dataset_file = self.dataset_dir / "jimple_dataset.jsonl"
        with open(dataset_file, 'w') as f:
            for entry in all_entries:
                f.write(json.dumps(entry) + '\n')
        
        duration = time.time() - start_time
        logger.info(f"Dataset generation completed in {duration:.2f} seconds")
        logger.info(f"Generated {len(all_entries)} total entries")
        logger.info(f"Dataset saved to {dataset_file}")

def verify_artifacts(artifacts: List[MavenArtifact]) -> List[MavenArtifact]:
    """Verify artifacts are accessible before processing."""
    logger.info("Verifying artifact URLs...")
    valid_artifacts = []
    
    def check_artifact(artifact: MavenArtifact) -> Tuple[MavenArtifact, bool]:
        source_url, compiled_url = artifact.get_urls()
        try:
            for url in [source_url, compiled_url]:
                response = requests.head(url, timeout=10)
                response.raise_for_status()
            return artifact, True
        except Exception as e:
            logger.warning(f"Failed to verify {artifact}: {str(e)}")
            return artifact, False
    
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(check_artifact, artifact) for artifact in artifacts]
        for future in tqdm(as_completed(futures), total=len(artifacts), desc="Verifying artifacts"):
            artifact, is_valid = future.result()
            if is_valid:
                valid_artifacts.append(artifact)
    
    logger.info(f"Verified {len(valid_artifacts)} of {len(artifacts)} artifacts")
    return valid_artifacts

def get_common_libraries() -> List[MavenArtifact]:
    return [
        # Core Java Libraries
        MavenArtifact("com.google.guava", "guava", "31.1-jre"),
        MavenArtifact("org.apache.commons", "commons-lang3", "3.12.0"),
        MavenArtifact("commons-io", "commons-io", "2.11.0"),
        MavenArtifact("org.apache.commons", "commons-collections4", "4.4"),
        MavenArtifact("org.apache.commons", "commons-text", "1.10.0"),
        
        # JSON Processing
        MavenArtifact("com.fasterxml.jackson.core", "jackson-databind", "2.13.3"),
        MavenArtifact("com.google.code.gson", "gson", "2.9.0"),
        MavenArtifact("org.json", "json", "20220320"),
        
        # HTTP Clients
        MavenArtifact("com.squareup.okhttp3", "okhttp", "4.9.3"),
        MavenArtifact("org.apache.httpcomponents", "httpclient", "4.5.13"),
        MavenArtifact("org.apache.httpcomponents.client5", "httpclient5", "5.2.1"),
        
        # Logging
        MavenArtifact("org.slf4j", "slf4j-api", "1.7.36"),
        MavenArtifact("ch.qos.logback", "logback-classic", "1.2.11"),
        MavenArtifact("org.apache.logging.log4j", "log4j-core", "2.19.0"),
        
        # Testing
        MavenArtifact("junit", "junit", "4.13.2"),
        MavenArtifact("org.mockito", "mockito-core", "4.6.1"),
        MavenArtifact("org.junit.jupiter", "junit-jupiter-api", "5.9.0"),
        MavenArtifact("org.assertj", "assertj-core", "3.23.1"),
        MavenArtifact("org.testcontainers", "testcontainers", "1.17.3"),
        
        # Spring Framework (core components)
        MavenArtifact("org.springframework", "spring-core", "5.3.20"),
        MavenArtifact("org.springframework.boot", "spring-boot-starter-web", "2.7.3"),
        MavenArtifact("org.springframework.boot", "spring-boot-starter-data-jpa", "2.7.3"),
        MavenArtifact("org.springframework.security", "spring-security-core", "5.7.3"),
        
        # Build Tools
        MavenArtifact("org.apache.maven", "maven-core", "3.8.5"),
        MavenArtifact("org.apache.maven.plugins", "maven-compiler-plugin", "3.10.1"),
        
        # Database
        MavenArtifact("org.hibernate", "hibernate-core", "5.6.10.Final"),
        MavenArtifact("mysql", "mysql-connector-java", "8.0.30"),
        MavenArtifact("org.postgresql", "postgresql", "42.5.0"),
        MavenArtifact("com.h2database", "h2", "2.1.214"),
        
        # Validation
        MavenArtifact("org.hibernate.validator", "hibernate-validator", "7.0.4.Final"),
        MavenArtifact("javax.validation", "validation-api", "2.0.1.Final"),
        
        # Utilities
        MavenArtifact("org.projectlombok", "lombok", "1.18.24"),
        MavenArtifact("com.google.code.findbugs", "jsr305", "3.0.2"),
        MavenArtifact("org.mapstruct", "mapstruct", "1.5.2.Final"),
        
        # API Documentation
        MavenArtifact("io.springfox", "springfox-boot-starter", "3.0.0"),
        MavenArtifact("org.springdoc", "springdoc-openapi-ui", "1.6.11"),
        
        # Caching
        MavenArtifact("com.github.ben-manes.caffeine", "caffeine", "3.1.1"),
        MavenArtifact("org.ehcache", "ehcache", "3.10.0"),
    ]

if __name__ == "__main__":
    try:
        # Verify artifacts first
        artifacts = get_common_libraries()
        valid_artifacts = verify_artifacts(artifacts)
        
        if not valid_artifacts:
            logger.error("No valid artifacts found. Exiting.")
            exit(1)
        
        # Initialize and run generator
        generator = MavenJimpleDatasetGenerator(
            output_dir="./jimple_dataset",
            soot_jar_path="./soot.jar"
        )
        generator.generate_dataset(valid_artifacts)
        
    except Exception as e:
        logger.error(f"Dataset generation failed: {str(e)}", exc_info=True)
        exit(1)
