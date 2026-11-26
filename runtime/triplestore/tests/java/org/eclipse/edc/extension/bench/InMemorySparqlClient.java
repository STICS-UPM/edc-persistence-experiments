package org.eclipse.edc.extension.bench;

import org.apache.jena.query.Dataset;
import org.apache.jena.query.Query;
import org.apache.jena.query.QueryExecution;
import org.apache.jena.query.QueryExecutionFactory;
import org.apache.jena.query.QueryFactory;
import org.apache.jena.query.ResultSet;
import org.apache.jena.query.ResultSetFormatter;
import org.apache.jena.sparql.resultset.ResultsFormat;
import org.apache.jena.system.Txn;
import org.apache.jena.tdb2.TDB2Factory;
import org.apache.jena.update.UpdateAction;
import org.eclipse.edc.extension.common.sparql.StreamlineSparqlClient;
import org.eclipse.edc.spi.monitor.Monitor;
import sparql.streamline.core.SparqlEndpointConfiguration;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * The connector's SPARQL client with the two HTTP calls replaced by an in-memory Jena dataset.
 * Everything else (literal helpers, selectColumnAsStream, selectSingleLiteral) is inherited
 * unchanged. Results are written with the same ResultSetFormatter calls that sparql-streamline
 * 1.1.9 makes in SparqlEndpoint.query after an HTTP query, so the stores parse the same JSON.
 * The dataset is an in-memory TDB2 dataset, the engine of the Fuseki container, and every call
 * runs in its own transaction, as Fuseki does per request. (A plain Jena in-memory dataset is not
 * equivalent: it ignores "WITH <g> INSERT ..." while <g> does not exist yet.)
 */
public class InMemorySparqlClient extends StreamlineSparqlClient {

    private final Dataset dataset = TDB2Factory.createDataset();

    public InMemorySparqlClient(Monitor monitor) {
        super(new SparqlEndpointConfiguration("mem:query", "mem:update"), monitor);
    }

    @Override
    public String sparqlSelect(String sparqlQuery) {
        try {
            Query query = QueryFactory.create(sparqlQuery);
            return Txn.calculateRead(dataset, () -> select(query));
        } catch (RuntimeException e) {
            // Same message as StreamlineSparqlClient; the cause is kept for the test report.
            throw new RuntimeException("SPARQL endpoint error: HTTP ", e);
        }
    }

    private String select(Query query) {
        try (QueryExecution exec = QueryExecutionFactory.create(query, dataset)) {
            var out = new ByteArrayOutputStream();
            if (query.isSelectType()) {
                ResultSetFormatter.output(out, exec.execSelect(), ResultsFormat.FMT_RS_JSON);
            } else if (query.isAskType()) {
                ResultSetFormatter.output(out, exec.execAsk(), ResultsFormat.convert(ResultsFormat.FMT_RS_JSON));
            } else {
                throw new IllegalArgumentException("the stores only send SELECT and ASK queries");
            }
            return out.toString(StandardCharsets.UTF_8);
        }
    }

    @Override
    public void sparqlUpdate(String sparqlUpdate) {
        try {
            Txn.executeWrite(dataset, () -> UpdateAction.parseExecute(sparqlUpdate, dataset));
        } catch (RuntimeException e) {
            throw new RuntimeException("SPARQL endpoint error: HTTP ", e);
        }
    }

    /** Test helper: an ASK on the raw dataset. */
    public boolean ask(String sparqlAsk) {
        return Txn.calculateRead(dataset, () -> {
            try (QueryExecution exec = QueryExecutionFactory.create(QueryFactory.create(sparqlAsk), dataset)) {
                return exec.execAsk();
            }
        });
    }

    /** Test helper: the values of one variable of a SELECT on the raw dataset, as plain strings. */
    public List<String> values(String sparqlSelect, String variable) {
        return Txn.calculateRead(dataset, () -> {
            var out = new ArrayList<String>();
            try (QueryExecution exec = QueryExecutionFactory.create(QueryFactory.create(sparqlSelect), dataset)) {
                ResultSet rs = exec.execSelect();
                rs.forEachRemaining(row -> {
                    var node = row.get(variable);
                    out.add(node == null ? null : node.isLiteral() ? node.asLiteral().getLexicalForm() : node.toString());
                });
            }
            return out;
        });
    }
}
