using System;
using System.Collections.Immutable;
using System.IO;
using System.Linq;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using Microsoft.CodeAnalysis.Text;
using OpenApiSourceGenerator;
using Reqnroll;
using Shouldly;

namespace OpenApiSourceGenerator.Tests.Features.Steps;

[Binding]
public sealed class OpenApiStepDefinitions(ScenarioContext scenarioContext)
{
    // For additional details on Reqnroll step definitions see https://go.reqnroll.net/doc-stepdef

    [Given("the OpenAPI specification:")]
    public void GivenTheOpenAPISpecification(string specification)
    {
        scenarioContext["OpenAPISpecification"] = specification;
    }

    [Given("the OpenAPI JSON specification:")]
    public void GivenTheOpenAPIJsonSpecification(string specification)
    {
        scenarioContext["OpenAPISpecification"] = specification;
        scenarioContext["OpenAPIFileExtension"] = "json";
    }

    [When("the code generator is executed")]
    public void WhenTheCodeGeneratorIsExecuted()
    {
        var specification = (string)scenarioContext["OpenAPISpecification"];

        // Create an instance of the source generator
        var generator = new OpenApiSourceGenerator();

        // Source generators should be tested using 'GeneratorDriver'
        GeneratorDriver driver = CSharpGeneratorDriver.Create(generator);

        // Add the OpenAPI specification as an additional file
        var extension = scenarioContext.ContainsKey("OpenAPIFileExtension")
            ? (string)scenarioContext["OpenAPIFileExtension"]
            : "yaml";
        driver = driver.AddAdditionalTexts([new TestAdditionalFile($"test.{extension}", specification)]);

        // To run generators, we can use an empty compilation
        var compilation = CSharpCompilation.Create(nameof(OpenApiStepDefinitions));

        // Run generators and get the new compilation
        driver.RunGeneratorsAndUpdateCompilation(compilation, out var newCompilation, out var diagnostics);

        // Store the generated code in the scenario context
        scenarioContext["GeneratedCompilation"] = newCompilation;
        scenarioContext["Diagnostics"] = diagnostics;
    }

    [Then("the generated code should compile without errors or nullable initialization warnings")]
    public void ThenTheGeneratedCodeShouldCompile()
    {
        var diagnostics = (ImmutableArray<Diagnostic>)scenarioContext["Diagnostics"];
        diagnostics.Where(diagnostic => diagnostic.Severity == DiagnosticSeverity.Error || diagnostic.Id == "CS8785")
            .ShouldBeEmpty();

        var references = ((string)AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES")!)
            .Split(Path.PathSeparator)
            .Select(path => MetadataReference.CreateFromFile(path));
        var compilation = ((CSharpCompilation)scenarioContext["GeneratedCompilation"])
            .AddReferences(references)
            .WithOptions(new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary, nullableContextOptions: NullableContextOptions.Enable));
        compilation.GetDiagnostics()
            .Where(diagnostic => diagnostic.Severity == DiagnosticSeverity.Error || diagnostic.Id == "CS8618")
            .ShouldBeEmpty();
    }

    [Then("the following code should be generated for the class {word}:")]
    public void ThenTheFollowingCodeShouldBeGenerated(string className, string expectedCode)
    {
        var newCompilation = (Compilation)scenarioContext["GeneratedCompilation"];
        
        // Get all generated syntax trees (excluding the empty compilation)
        var generatedTrees = newCompilation.SyntaxTrees
            .Where(t => !string.IsNullOrEmpty(t.FilePath))
            .ToList();

        // Verify that code was generated
        if (generatedTrees.Count == 0)
        {
            throw new Exception("No code was generated");
        }

        // Get the generated code for the specified class
        
        var generatedCode = generatedTrees.First(t =>
            t.GetRoot()
                .DescendantNodes()
                .OfType<ClassDeclarationSyntax>()
                .Any(c => c.Identifier.ValueText == className)
        );
        
        // Parse both into syntax trees
        var generatedTree = CSharpSyntaxTree.ParseText(generatedCode.ToString());
        var expectedTree = CSharpSyntaxTree.ParseText(expectedCode);

        // Normalize both trees by reformatting them (this removes whitespace/indentation differences)
        var generatedRoot = generatedTree.GetRoot().NormalizeWhitespace();
        var expectedRoot = expectedTree.GetRoot().NormalizeWhitespace();
        
        // Use the custom diff to find differences (if any)
        var diff = generatedRoot.FindFirstDiff(expectedRoot);
        
        if (diff != null)
        {
            // Provide detailed error message if there's a difference
            var message = $"Syntax trees differ: {diff.Message}\n" +
                          $"Generated: {diff.Left} at {diff.LeftLocation}\n" +
                          $"Expected: {diff.Right} at {diff.RightLocation}\n\n" +
                          $"Generated code:\n{generatedRoot.ToFullString()}\n\n" +
                          $"Expected code:\n{expectedRoot.ToFullString()}";
            throw new Exception(message);
        }
        
        // Final equivalence check
        generatedRoot.IsEquivalentTo(expectedRoot).ShouldBeTrue();
    }

    [Then("the following code should be generated for the enum {word}:")]
    public void ThenTheFollowingCodeShouldBeGeneratedForTheEnum(string enumName, string expectedCode)
    {
        var newCompilation = (Compilation)scenarioContext["GeneratedCompilation"];

        var generatedTrees = newCompilation.SyntaxTrees
            .Where(t => !string.IsNullOrEmpty(t.FilePath))
            .ToList();

        if (generatedTrees.Count == 0)
        {
            throw new Exception("No code was generated");
        }

        var generatedCode = generatedTrees.First(t =>
            t.GetRoot()
                .DescendantNodes()
                .OfType<EnumDeclarationSyntax>()
                .Any(c => c.Identifier.ValueText == enumName)
        );

        var generatedTree = CSharpSyntaxTree.ParseText(generatedCode.ToString());
        var expectedTree = CSharpSyntaxTree.ParseText(expectedCode);

        var generatedRoot = generatedTree.GetRoot().NormalizeWhitespace();
        var expectedRoot = expectedTree.GetRoot().NormalizeWhitespace();

        var diff = generatedRoot.FindFirstDiff(expectedRoot);

        if (diff != null)
        {
            var message = $"Syntax trees differ: {diff.Message}\n" +
                          $"Generated: {diff.Left} at {diff.LeftLocation}\n" +
                          $"Expected: {diff.Right} at {diff.RightLocation}\n\n" +
                          $"Generated code:\n{generatedRoot.ToFullString()}\n\n" +
                          $"Expected code:\n{expectedRoot.ToFullString()}";
            throw new Exception(message);
        }

        generatedRoot.IsEquivalentTo(expectedRoot).ShouldBeTrue();
    }
}
